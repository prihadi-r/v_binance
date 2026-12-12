# -*- coding: utf-8 -*-
"""Uji alur penyimpanan hasil scan dengan klien Binance palsu (tanpa jaringan)."""
from datetime import datetime, timezone
from unittest.mock import patch

from odoo import fields
from odoo.tests import TransactionCase, tagged

from ..models import scanner

STEP_6H = 6 * 3600 * 1000
LAST_OPEN = datetime(2026, 12, 2, 0, 0, tzinfo=timezone.utc)
NOW = datetime(2026, 12, 2, 7, 30, tzinfo=timezone.utc)


def _raw_klines(count=400, last_open=LAST_OPEN, step=STEP_6H, start=100.0):
    last_open_ms = int(last_open.timestamp() * 1000)
    rows = []
    for index in range(count):
        open_ms = last_open_ms - (count - 1 - index) * step
        close_ms = open_ms + step - 1
        price = start + index * 0.5
        rows.append([open_ms, str(price), str(price + 1), str(price - 1),
                     str(price + 0.5), "10", close_ms, "1000000", 5, "5", "5", "0"])
    return rows


class FakeClient:
    """Meniru BinanceClient tanpa HTTP."""

    def __init__(self, klines_by_symbol, now_ms=None):
        self.klines_by_symbol = klines_by_symbol
        self.now_ms = now_ms or int(NOW.timestamp() * 1000)
        self.calls = []

    def server_time_ms(self):
        return self.now_ms

    def tickers_24h(self):
        return [{"symbol": symbol, "quoteVolume": str(1_000_000 * (i + 1)),
                 "lastPrice": "100"}
                for i, symbol in enumerate(self.klines_by_symbol)]

    def klines(self, symbol, interval, limit=1000):
        self.calls.append((symbol, interval, limit))
        return self.klines_by_symbol[symbol]


@tagged("post_install", "-at_install")
class TestScanFlow(TransactionCase):
    def setUp(self):
        super().setUp()
        self.timeframe = self.env.ref("v_binance.v_binance_tf_6h")
        self.run_model = self.env["v_binance.run"]
        self.client = FakeClient({
            "AAAUSDT": _raw_klines(),
            "BBBUSDT": _raw_klines(start=500.0),
            "SHORTUSDT": _raw_klines(count=20),
        })

    def _scan(self, **kwargs):
        with patch.object(type(self.run_model), "_client", lambda _model: self.client):
            return self.run_model._scan_timeframe(self.timeframe, force=True, **kwargs)

    def test_run_is_created_for_last_closed_candle(self):
        run = self._scan()
        self.assertEqual(run.state, "done")
        self.assertEqual(run.candle_time, datetime(2026, 12, 2, 0, 0))
        self.assertEqual(run.scanned, 2)
        self.assertEqual(run.skipped, 1)  # SHORTUSDT < min_bars 300
        self.assertIn("SHORTUSDT", run.log or "")
        self.assertEqual(len(run.line_ids), 2)

    def test_line_values_are_normalised(self):
        run = self._scan()
        line = run.line_ids.filtered(lambda record: record.symbol_id.name == "AAAUSDT")
        closes = [float(row[4]) for row in self.client.klines("AAAUSDT", "6h")]
        self.assertEqual(line.bars, len(closes))
        self.assertAlmostEqual(line.close, closes[-1], places=6)
        # macd_pct disimpan 4 desimal, macd 8 desimal -> bandingkan dengan toleransi
        self.assertAlmostEqual(line.macd_pct, 100.0 * line.macd / line.close, delta=1e-3)
        self.assertGreater(line.adx, 0.0)

    def test_second_scan_of_same_candle_is_skipped(self):
        first = self._scan()
        with patch.object(type(self.run_model), "_client", lambda _model: self.client):
            second = self.run_model._scan_timeframe(self.timeframe)
        self.assertEqual(first.id, second.id)
        self.assertEqual(self.run_model.search_count(
            [("timeframe_id", "=", self.timeframe.id)]), 1)

    def test_force_rescan_replaces_lines(self):
        run = self._scan()
        before = len(run.line_ids)
        with patch.object(type(self.run_model), "_client", lambda _model: self.client):
            run = self.run_model._scan_timeframe(self.timeframe, force=True)
        self.assertEqual(len(run.line_ids), before)
        self.assertEqual(run.scanned, 2)

    def test_backfill_creates_one_run_per_candle(self):
        with patch.object(type(self.run_model), "_client", lambda _model: self.client):
            created = self.run_model._backfill_timeframe(self.timeframe, 3)
        self.assertEqual(created, 3)
        runs = self.run_model.search([("timeframe_id", "=", self.timeframe.id),
                                      ("source", "=", "backfill")])
        self.assertEqual(len(runs), 3)
        self.assertTrue(all(run.scanned == 2 for run in runs))
        self.assertEqual(len(runs[0].line_ids), 2)
        # backfill kedua tidak menduplikasi candle yang sama
        with patch.object(type(self.run_model), "_client", lambda _model: self.client):
            self.assertEqual(self.run_model._backfill_timeframe(self.timeframe, 3), 0)


@tagged("post_install", "-at_install")
class TestDashboard(TransactionCase):
    def test_board_view_is_filled_with_action_ids(self):
        view = self.env.ref("v_binance.view_v_binance_board_form")
        arch = view.arch
        self.assertIn("<action ", arch)
        self.assertNotIn("%(", arch)
        rendered = self.env["board.board"].get_view(view_id=view.id, view_type="form")
        self.assertIn('js_class="board"', rendered["arch"])

    def test_timeframes_are_seeded(self):
        codes = set(self.env["v_binance.timeframe"].search([]).mapped("code"))
        self.assertEqual(codes, {"6H", "1D", "1W", "1M"})


@tagged("post_install", "-at_install")
class TestFastSnapshot(TransactionCase):
    """Snapshot 15M harus ikut candle terbaru, bukan bertahan 60 menit."""

    def setUp(self):
        super().setUp()
        self.fixed = fields.Datetime.to_datetime("2026-12-02 01:30:00")
        symbol = self.env["v_binance.symbol"].create({"name": "AAAUSDT"})
        self.row = self.env["v_binance.fast"].create({
            "candle_time": "2026-12-02 01:15:00",
            "symbol_id": symbol.id,
            "direction": "up",
            "rank": 1,
            "adx": 30.0,
            "is_latest": True,
        })
        self.env["ir.config_parameter"].sudo().set_param(
            "v_binance.fast_last_candle", "")

    def test_new_candle_without_signal_clears_old_snapshot(self):
        model = self.env["v_binance.fast"]
        with patch.object(type(model), "_latest_closed_candle", lambda m: self.fixed), \
             patch.object(type(model), "_config", lambda m: {
                 "top": 5, "universe": 10, "min_turnover": 0.0,
                 "max_age_minutes": 60}), \
             patch.object(type(model), "_expire_stale", lambda m, minutes=None: 0), \
             patch.object(type(self.env["v_binance.run"]), "_client", lambda m: None), \
             patch.object(type(self.env["v_binance.trend"]), "_stock_bases",
                          lambda m: set()), \
             patch.object(scanner, "futures_client", lambda env: None), \
             patch.object(scanner, "fast_scan", lambda *a, **k: []):
            created = model._run_snapshot()
        self.assertEqual(created, 0)
        self.row.invalidate_recordset()
        self.assertFalse(self.row.is_latest)
        self.assertEqual(
            self.env["ir.config_parameter"].sudo().get_param("v_binance.fast_last_candle"),
            "2026-12-02 01:30:00")

    def test_same_candle_is_not_scanned_twice(self):
        model = self.env["v_binance.fast"]
        self.env["ir.config_parameter"].sudo().set_param(
            "v_binance.fast_last_candle", "2026-12-02 01:30:00")
        with patch.object(type(model), "_latest_closed_candle", lambda m: self.fixed), \
             patch.object(scanner, "fast_scan",
                          side_effect=AssertionError("tidak boleh memindai")):
            self.assertEqual(model._run_snapshot(), 0)
