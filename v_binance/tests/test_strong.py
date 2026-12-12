# -*- coding: utf-8 -*-
"""Uji kriteria sinyal tren kuat dan peringkat multi-timeframe."""
from odoo.tests import TransactionCase, tagged

from ..models import scanner


def _tf(full=False, di=True, hist=True, macd=False, adx_cross=False, adx_strong=False):
    return {"full": full, "di": di, "hist": hist, "macd": macd,
            "adx_cross": adx_cross, "adx_strong": adx_strong}


def _row(symbol, adx, up_full=0, up_score=0, down_full=0, down_score=0,
         aligned=("up", "down"), tf=None, macd=0.0, perpetual=True,
         dir3_up=True, dir3_down=True):
    tf = tf or {}
    return {
        "symbol": symbol,
        "adx": adx,
        "macd": macd,
        "is_perpetual": perpetual,
        # 3 candle harian searah: wajib sejak aturan G,G,G / R,R,R.
        "dir3_up": dir3_up,
        "dir3_down": dir3_down,
        "di_aligned": {"up": "up" in aligned, "down": "down" in aligned},
        "flags": {
            "up": {"full": up_full, "score": up_score, "detail": "6H:- 1D:- 1W:-"},
            "down": {"full": down_full, "score": down_score, "detail": "6H:- 1D:- 1W:-"},
        },
        "tf": {
            "up": {c: tf.get(c, _tf()) for c in ("6H", "1D", "1W")},
            "down": {c: tf.get(c, _tf()) for c in ("6H", "1D", "1W")},
        },
    }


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

        self.assertFalse(self._line(adx_cross_up_bars=-1).strong_up)   # ADX tidak tembus 20
        self.assertFalse(self._line(plus_di=5.0, minus_di=30.0).strong_up)  # arah DI salah
        self.assertFalse(self._line(macd_cross_up_bars=-1).strong_up)  # MACD tidak tembus 0
        self.assertFalse(self._line(hist=-1.0).strong_up)              # histogram merah
        self.assertFalse(self._line(adx=18.0).strong_up)               # ADX masih di bawah 20

    def test_downtrend_mirror(self):
        line = self._line(plus_di=8.0, minus_di=32.0,
                          macd_cross_up_bars=-1, macd_cross_down_bars=2, hist=-0.5)
        self.assertTrue(line.strong_down)
        self.assertFalse(line.strong_up)
        self.assertFalse(self._line(plus_di=8.0, minus_di=32.0, hist=-0.5).strong_down)


class TestRankStrong(TransactionCase):
    def test_di_alignment_is_mandatory(self):
        one_d = _tf(full=True)
        rows = [_row("UPONLY", 30, up_full=1, aligned=("up",), tf={"1D": one_d}),
                _row("DOWNONLY", 30, down_full=1, aligned=("down",), tf={"1D": one_d})]
        self.assertEqual([r["symbol"] for r in scanner.rank_strong(rows, "up")], ["UPONLY"])
        self.assertEqual([r["symbol"] for r in scanner.rank_strong(rows, "down")], ["DOWNONLY"])

    def test_three_daily_candles_are_mandatory(self):
        one_d = _tf(full=True)
        rows = [_row("GGG", 30, up_full=1, tf={"1D": one_d},
                     dir3_up=True, dir3_down=False),
                _row("RRR", 30, down_full=1, tf={"1D": one_d},
                     dir3_up=False, dir3_down=True)]
        self.assertEqual([r["symbol"] for r in scanner.rank_strong(rows, "up")], ["GGG"])
        self.assertEqual([r["symbol"] for r in scanner.rank_strong(rows, "down")], ["RRR"])

    def test_order_by_full_then_score_then_adx(self):
        full = _tf(full=True, macd=True, adx_cross=True)
        one_d = _tf(full=True, macd=True, adx_cross=True)
        rows = [
            _row("A", 40, up_full=3, up_score=9,
                 tf={"6H": full, "1D": full, "1W": full}),
            _row("B", 25, up_full=2, up_score=4, tf={"1D": one_d}),
            _row("C", 35, up_full=2, up_score=6, tf={"1D": one_d}),
            _row("D", 50, up_full=2, up_score=6, tf={"1D": one_d}),
        ]
        # strict: hanya yang penuh di ketiga TF
        self.assertEqual([r["symbol"] for r in scanner.rank_strong(rows, "up", mode="strict")],
                         ["A"])
        # entry: 1D penuh, TF lain cukup searah. A juga memenuhi entry karena
        # ketiga TF-nya penuh, jadi ia tetap yang pertama.
        self.assertEqual([r["symbol"] for r in scanner.rank_strong(rows, "up", mode="entry")],
                         ["A", "D", "C", "B"])

    def test_required_full_timeframes(self):
        full = _tf(full=True, macd=True, adx_cross=True)
        rows = [_row("A", 30, up_full=1, tf={"1D": full}),
                _row("B", 30, up_full=3, tf={"6H": full, "1D": full, "1W": full})]
        self.assertEqual([r["symbol"] for r in scanner.rank_strong(
            rows, "up", required=2, mode="strict")], ["B"])
        self.assertEqual(len(scanner.rank_strong(rows, "up", mode="entry")), 2)

    def test_downtrend_only_perpetual(self):
        spot = _row("SPOTONLY", 40, aligned=("down",), perpetual=False,
                    tf={"1D": _tf(full=True)})
        perp = _row("PERPONLY", 40, aligned=("down",), perpetual=True,
                    tf={"1D": _tf(full=True)})
        picked = [r["symbol"] for r in scanner.rank_strong([spot, perp], "down")]
        self.assertEqual(picked, ["PERPONLY"])

    def test_loose_mode_needs_strength_and_side(self):
        rows = [_row("KUAT", 30, macd=1.0), _row("LEMAH", 15, macd=1.0),
                _row("SALAH", 30, macd=-1.0)]
        picked = [r["symbol"] for r in scanner.rank_strong(rows, "up", mode="loose")]
        self.assertEqual(picked, ["KUAT"])
        self.assertEqual([r["symbol"] for r in scanner.rank_strong(rows, "down", mode="loose")],
                         ["SALAH"])

    def test_top_limit(self):
        full = _tf(full=True, macd=True, adx_cross=True)
        rows = [_row("S%d" % i, 20 + i, up_score=i, tf={"1D": full}) for i in range(10)]
        self.assertEqual(len(scanner.rank_strong(rows, "up", top=5)), 5)


def _row_1d(symbol, adx4h, up=True, perpetual=True, di=True, hist=True,
            dir3=True, adx_ok=True):
    direction = "up" if up else "down"
    return {
        "symbol": symbol,
        "adx": adx4h,
        "is_perpetual": perpetual,
        "dir3_up": dir3 and up,
        "dir3_down": dir3 and not up,
        "tf": {
            "up": {"4H": {"di": di, "hist": hist, "adx_ok": adx_ok}},
            "down": {"4H": {"di": di, "hist": hist, "adx_ok": adx_ok}},
        },
        "flags": {direction: {"full": 2, "score": 4, "detail": "4H:Y 1D:Y"}},
    }


@tagged("post_install", "-at_install")
class TestRankStrong1D(TransactionCase):
    def test_requires_three_candles_and_4h_agreement(self):
        rows = [
            _row_1d("OK", 30),
            _row_1d("NODIR", 30, dir3=False),
            _row_1d("NODI", 30, di=False),
            _row_1d("NOHIST", 30, hist=False),
        ]
        picked = [r["symbol"] for r in scanner.rank_strong_1d(rows, "up")]
        self.assertEqual(picked, ["OK"])

    def test_downtrend_only_perpetual(self):
        rows = [_row_1d("SPOT", 30, up=False, perpetual=False),
                _row_1d("PERP", 30, up=False, perpetual=True)]
        picked = [r["symbol"] for r in scanner.rank_strong_1d(rows, "down")]
        self.assertEqual(picked, ["PERP"])

    def test_ranked_by_4h_adx(self):
        rows = [_row_1d("LOW", 15), _row_1d("HIGH", 45), _row_1d("MID", 30)]
        picked = [r["symbol"] for r in scanner.rank_strong_1d(rows, "up")]
        self.assertEqual(picked, ["HIGH", "MID", "LOW"])

    def test_require_4h_adx(self):
        rows = [_row_1d("WEAK", 30, adx_ok=False), _row_1d("STRONG", 30, adx_ok=True)]
        self.assertEqual([r["symbol"] for r in scanner.rank_strong_1d(
            rows, "up", require_4h_adx=True)], ["STRONG"])

    def test_top_limit(self):
        rows = [_row_1d("S%d" % i, 20 + i) for i in range(10)]
        self.assertEqual(len(scanner.rank_strong_1d(rows, "up", top=5)), 5)
