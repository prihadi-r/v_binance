# -*- coding: utf-8 -*-
"""Uji peringkat tren 7 hari (tanpa jaringan)."""
import datetime

from odoo.tests import TransactionCase, tagged

from ..models import scanner

UTC = datetime.timezone.utc
END_DATE = datetime.date(2026, 12, 1)
NOW_MS = int(datetime.datetime(2026, 12, 2, 12, 0, tzinfo=UTC).timestamp() * 1000)
STEP_MS = 24 * 3600 * 1000


class FakeClient:
    """Klien palsu: tiap simbol punya perubahan harga yang sudah ditentukan."""

    def __init__(self, changes):
        self.changes = changes
        self.now_ms = NOW_MS

    def server_time_ms(self):
        return self.now_ms

    def tickers_24h(self):
        return [{"symbol": symbol, "quoteVolume": str(10_000_000), "lastPrice": "1"}
                for symbol in self.changes]

    def klines(self, symbol, interval, limit=40):
        change = self.changes[symbol]
        rows = []
        last_open = int(datetime.datetime(2026, 12, 1, tzinfo=UTC).timestamp() * 1000)
        for i in range(40):
            open_ms = last_open - (39 - i) * STEP_MS
            close_ms = open_ms + STEP_MS - 1
            offset = i - 32          # i=32 -> 7 candle sebelum candle terakhir
            price = 100.0 * (1 + change / 100.0 * offset / 7.0)
            rows.append([open_ms, str(price), str(price * 1.01), str(price * 0.99),
                         str(price), "10", close_ms, "1000000", 5, "5", "5", "0"])
        return rows


@tagged("post_install", "-at_install")
class TestTrendSnapshot(TransactionCase):
    def _run(self, changes, top_n=50, min_turnover=1_000_000):
        client = FakeClient(changes)
        return scanner.trend_snapshot(client, END_DATE, min_turnover=min_turnover,
                                      top_n=top_n, max_workers=4)

    def test_ranks_top_and_bottom(self):
        changes = {}
        for i in range(120):
            changes["UP%dUSDT" % i] = 5.0 + i * 0.5      # 5% .. 64.5%
            changes["DN%dUSDT" % i] = -5.0 - i * 0.5     # -5% .. -64.5%
        outcome = self._run(changes)

        gainers = [r for r in outcome["rows"] if r["side"] == "gainer"]
        losers = [r for r in outcome["rows"] if r["side"] == "loser"]
        self.assertEqual(len(gainers), 50)
        self.assertEqual(len(losers), 50)

        # peringkat 1 = perubahan paling ekstrem di sisinya
        self.assertEqual(gainers[0]["rank"], 1)
        self.assertGreater(gainers[0]["change_pct"], gainers[-1]["change_pct"])
        self.assertLess(losers[0]["change_pct"], losers[-1]["change_pct"])

        # kenaikan tertinggi adalah UP119 (64.5%), penurunan terdalam DN119
        self.assertEqual(gainers[0]["symbol"], "UP119USDT")
        self.assertAlmostEqual(gainers[0]["change_pct"], 64.5, places=3)
        self.assertEqual(losers[0]["symbol"], "DN119USDT")
        self.assertAlmostEqual(losers[0]["change_pct"], -64.5, places=3)

    def test_change_is_seven_candles(self):
        outcome = self._run({"AAAUSDT": 12.5}, top_n=1)
        row = outcome["rows"][0]
        self.assertAlmostEqual(row["change_pct"], 12.5, places=3)
        self.assertAlmostEqual(row["close_first"], 100.0, places=6)
        self.assertAlmostEqual(row["close_last"], 112.5, places=6)

    def test_turnover_filter(self):
        outcome = scanner.trend_snapshot(
            FakeClient({"AAAUSDT": 5.0}), END_DATE,
            min_turnover=20_000_000, top_n=10)
        self.assertEqual(outcome["rows"], [])

    def test_stock_tokens_are_excluded(self):
        outcome = scanner.trend_snapshot(
            FakeClient({"NVDABUSDT": 30.0, "AAAUSDT": 5.0}), END_DATE,
            top_n=10, excluded_bases={"NVDAB"})
        self.assertEqual([r["symbol"] for r in outcome["rows"]], ["AAAUSDT"])

    def test_short_history_is_skipped(self):
        client = FakeClient({"AAAUSDT": 5.0})
        original = client.klines

        def short_klines(symbol, interval, limit=40):
            return original(symbol, interval, limit)[-10:]

        client.klines = short_klines
        outcome = scanner.trend_snapshot(client, END_DATE, top_n=10)
        self.assertEqual(outcome["rows"], [])
