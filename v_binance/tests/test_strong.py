# -*- coding: utf-8 -*-
"""Uji kriteria sinyal tren kuat dan konfluensi 6H/1D/1W."""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestStrongFlag(TransactionCase):
    def setUp(self):
        super().setUp()
        self.symbol = self.env["v_binance.symbol"].create({"name": "ZZZUSDT"})
        self.timeframe = self.env.ref("v_binance.v_binance_tf_1d")
        self.run = self.env["v_binance.run"].create({
            "timeframe_id": self.timeframe.id,
            "candle_time": "2026-12-01 00:00:00",
            "state": "done",
        })

    def _line(self, **values):
        base = {
            "run_id": self.run.id,
            "symbol_id": self.symbol.id,
            "adx": 25.0,
            "adx_cross_up_bars": 1,
            "plus_di": 30.0,
            "minus_di": 10.0,
            "macd_cross_up_bars": 0,
            "macd_cross_down_bars": -1,
            "hist": 1.0,
        }
        base.update(values)
        return self.env["v_binance.line"].create(base)

    def test_uptrend_requires_all_conditions(self):
        line = self._line()
        self.assertTrue(line.strong_up)
        self.assertFalse(line.strong_down)

        # ADX tidak menembus 20 -> gugur
        self.assertFalse(self._line(adx_cross_up_bars=-1).strong_up)
        # +DI di bawah -DI -> gugur
        self.assertFalse(self._line(plus_di=5.0, minus_di=30.0).strong_up)
        # MACD tidak menembus 0 ke atas -> gugur
        self.assertFalse(self._line(macd_cross_up_bars=-1).strong_up)
        # histogram merah -> gugur
        self.assertFalse(self._line(hist=-1.0).strong_up)
        # ADX di bawah 20 -> gugur
        self.assertFalse(self._line(adx=18.0).strong_up)

    def test_downtrend_mirror(self):
        line = self._line(plus_di=8.0, minus_di=32.0,
                          macd_cross_up_bars=-1, macd_cross_down_bars=2, hist=-0.5)
        self.assertTrue(line.strong_down)
        self.assertFalse(line.strong_up)
        self.assertFalse(self._line(plus_di=8.0, minus_di=32.0, hist=-0.5).strong_down)


@tagged("post_install", "-at_install")
class TestStrongSnapshot(TransactionCase):
    def setUp(self):
        super().setUp()
        self.symbol = self.env["v_binance.symbol"].create({"name": "YYYUSDT"})
        self.Run = self.env["v_binance.run"]
        self.Line = self.env["v_binance.line"]
        self.env["v_binance.strong"].search([]).unlink()

    def _add_tf(self, xmlid, candle, up=True, down=False):
        tf = self.env.ref(xmlid)
        run = self.Run.create({
            "timeframe_id": tf.id,
            "candle_time": candle,
            "state": "done",
        })
        self.Line.create({
            "run_id": run.id,
            "symbol_id": self.symbol.id,
            "adx": 26.0,
            "adx_cross_up_bars": 0,
            "plus_di": 30.0 if up else 8.0,
            "minus_di": 10.0 if up else 32.0,
            "macd_cross_up_bars": 0 if up else -1,
            "macd_cross_down_bars": -1 if up else 0,
            "hist": 1.0 if up else -1.0,
        })
        return run

    def test_needs_three_timeframes(self):
        Strong = self.env["v_binance.strong"]
        self._add_tf("v_binance.v_binance_tf_6h", "2026-12-01 18:00:00")
        self._add_tf("v_binance.v_binance_tf_1d", "2026-12-01 00:00:00")
        self.assertEqual(Strong._run_snapshot(), 0)      # baru 2 TF

        self._add_tf("v_binance.v_binance_tf_1w", "2026-11-30 00:00:00")
        self.assertGreaterEqual(Strong._run_snapshot(), 1)
        rows = Strong.search([("is_latest", "=", True)])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows.direction, "up")
        self.assertEqual(rows.match_count, 3)

    def test_mixed_timeframes_rejected(self):
        Strong = self.env["v_binance.strong"]
        self._add_tf("v_binance.v_binance_tf_6h", "2026-12-01 18:00:00", up=True)
        self._add_tf("v_binance.v_binance_tf_1d", "2026-12-01 00:00:00", up=False, down=True)
        self._add_tf("v_binance.v_binance_tf_1w", "2026-11-30 00:00:00", up=True)
        self.assertEqual(Strong._run_snapshot(), 0)      # arah tidak sepakat
