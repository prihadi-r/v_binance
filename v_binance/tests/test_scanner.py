# -*- coding: utf-8 -*-
"""Uji logika scanner yang bebas Odoo: kalender candle, universe, evaluasi."""
from datetime import datetime, timezone

from odoo.tests import TransactionCase, tagged

from ..models import scanner

UTC = timezone.utc


def _candles(closes, start_ms=0, step_ms=6 * 3600 * 1000):
    candles = []
    for index, close in enumerate(closes):
        open_ms = start_ms + index * step_ms
        candles.append({
            "open_time": open_ms,
            "close_time": open_ms + step_ms - 1,
            "open": close - 0.5,
            "high": close + 1.0,
            "low": close - 1.0,
            "close": close,
            "volume": 10.0,
            "quote_volume": 1_000_000.0,
        })
    return candles


def _rising_tail():
    """Datar 45 bar lalu naik 14 bar: MACD signal menanjak, ADX tinggi.

    Tren linear murni membuat MACD mendatar (signal_up False), jadi bagian
    akhir sengaja dibuat berakselerasi.
    """
    return [100.0] * 45 + [100.0 + i for i in range(1, 15)]


class TestCalendar(TransactionCase):
    def test_6h_boundaries(self):
        now = datetime(2026, 12, 2, 10, 35, tzinfo=UTC)
        self.assertEqual(scanner.last_closed_start("6H", now),
                         datetime(2026, 12, 2, 0, 0, tzinfo=UTC))
        # tepat pada batas: candle 00:00 baru saja close
        boundary = datetime(2026, 12, 2, 6, 0, tzinfo=UTC)
        self.assertEqual(scanner.last_closed_start("6H", boundary),
                         datetime(2026, 12, 2, 0, 0, tzinfo=UTC))
        self.assertEqual(scanner.next_close("6H", datetime(2026, 12, 2, 0, 0, tzinfo=UTC)),
                         datetime(2026, 12, 2, 6, 0, tzinfo=UTC))

    def test_1d_boundaries(self):
        now = datetime(2026, 12, 2, 23, 59, tzinfo=UTC)
        self.assertEqual(scanner.last_closed_start("1D", now),
                         datetime(2026, 12, 1, 0, 0, tzinfo=UTC))

    def test_1w_starts_on_monday(self):
        # 2026-12-02 hari Rabu; candle mingguan terakhir dibuka Senin 2026-11-23
        now = datetime(2026, 12, 2, 10, 35, tzinfo=UTC)
        self.assertEqual(now.weekday(), 2)
        self.assertEqual(scanner.last_closed_start("1W", now),
                         datetime(2026, 11, 23, 0, 0, tzinfo=UTC))
        self.assertEqual(scanner.next_close("1W", datetime(2026, 11, 30, 0, 0, tzinfo=UTC)),
                         datetime(2026, 12, 7, 0, 0, tzinfo=UTC))

    def test_1m_boundaries_and_year_rollover(self):
        self.assertEqual(scanner.last_closed_start("1M", datetime(2026, 12, 2, 5, 0, tzinfo=UTC)),
                         datetime(2026, 11, 1, 0, 0, tzinfo=UTC))
        self.assertEqual(scanner.last_closed_start("1M", datetime(2026, 1, 15, 5, 0, tzinfo=UTC)),
                         datetime(2025, 12, 1, 0, 0, tzinfo=UTC))
        self.assertEqual(scanner.next_close("1M", datetime(2026, 12, 1, 0, 0, tzinfo=UTC)),
                         datetime(2027, 1, 1, 0, 0, tzinfo=UTC))


@tagged("post_install", "-at_install")
class TestUniverse(TransactionCase):
    def test_excludes_stablecoins_and_fiat(self):
        tickers = [
            {"symbol": "BTCUSDT", "quoteVolume": "900", "lastPrice": "60000"},
            {"symbol": "USDCUSDT", "quoteVolume": "800", "lastPrice": "1"},
            {"symbol": "USD1USDT", "quoteVolume": "700", "lastPrice": "1"},
            {"symbol": "EURUSDT", "quoteVolume": "600", "lastPrice": "1.1"},
            {"symbol": "USDTUSDT", "quoteVolume": "500", "lastPrice": "1"},
            {"symbol": "ETHUSDT", "quoteVolume": "400", "lastPrice": "1600"},
            {"symbol": "RWUSDUSDT", "quoteVolume": "750", "lastPrice": "1"},
            {"symbol": "BTCEUR", "quoteVolume": "300", "lastPrice": "50000"},
        ]
        result = scanner.select_universe(tickers, 10)
        self.assertEqual([row["symbol"] for row in result], ["BTCUSDT", "ETHUSDT"])

    def test_top_n_is_respected(self):
        tickers = [
            {"symbol": f"COIN{i}USDT", "quoteVolume": str(100 - i), "lastPrice": "1"}
            for i in range(10)
        ]
        self.assertEqual(len(scanner.select_universe(tickers, 3)), 3)


@tagged("post_install", "-at_install")
class TestCandles(TransactionCase):
    def test_unclosed_candle_is_dropped(self):
        step = 6 * 3600 * 1000
        raw = [
            [0, "1", "2", "0.5", "1.5", "10", step - 1, "100", 1, "5", "5", "0"],
            [step, "1", "2", "0.5", "1.6", "10", 2 * step - 1, "100", 1, "5", "5", "0"],
        ]
        # sekarang tepat di tengah candle kedua
        closed = scanner.closed_candles(raw, step + 10)
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["close_time"], step - 1)

    def test_evaluate_requires_warmup(self):
        candles = _candles(_rising_tail())
        series = scanner.candle_series(candles)
        cfg = {"macd_pct_max": 1000.0, "adx_band": False, "adx_min": 0.0,
               "adx_max": 30.0, "slope_bars": 1}
        self.assertIsNone(scanner.evaluate_at(series, cfg, 5))
        self.assertIsNotNone(scanner.evaluate_at(series, cfg, -1))

    def test_evaluate_matching_rules(self):
        candles = _candles(_rising_tail())
        series = scanner.candle_series(candles)
        cfg = {"macd_pct_max": 1000.0, "adx_band": False, "adx_min": 0.0,
               "adx_max": 30.0, "slope_bars": 1}
        result = scanner.evaluate_at(series, cfg, -1)
        self.assertTrue(result["signal_up"])
        self.assertTrue(result["macd_ok"])
        self.assertTrue(result["matched"])

        # ambang MACD sangat ketat -> tidak lolos meski tren naik
        cfg["macd_pct_max"] = 1e-9
        result = scanner.evaluate_at(series, cfg, -1)
        self.assertFalse(result["macd_ok"])
        self.assertFalse(result["matched"])

        # band ADX aktif dan sempit -> ADX ~100 gagal
        cfg = {"macd_pct_max": 1000.0, "adx_band": True, "adx_min": 0.0,
               "adx_max": 30.0, "slope_bars": 1}
        result = scanner.evaluate_at(series, cfg, -1)
        self.assertGreater(result["adx"], 30.0)
        self.assertFalse(result["adx_ok"])
        self.assertFalse(result["matched"])

    def test_macd_pct_is_normalised(self):
        candles = _candles(_rising_tail())
        series = scanner.candle_series(candles)
        cfg = {"macd_pct_max": 1000.0, "adx_band": False, "adx_min": 0.0,
               "adx_max": 30.0, "slope_bars": 1}
        result = scanner.evaluate_at(series, cfg, -1)
        expected = 100.0 * result["macd"] / result["close"]
        self.assertAlmostEqual(result["macd_pct"], expected, places=10)


def _fast_row(symbol, change=1.0, hist=1.0, perp=True, direction="up"):
    up = direction == "up"
    return {
        "symbol": symbol,
        "adx": 30.0,
        "adx_ok": True,
        "plus_di": 30.0 if up else 10.0,
        "minus_di": 10.0 if up else 30.0,
        "hist": hist,
        "change_pct": change,
        "is_perpetual": perp,
    }


@tagged("post_install", "-at_install")
class TestFastPick(TransactionCase):
    def test_bullish_requires_green_candle(self):
        rows = [_fast_row("GREEN", change=1.0), _fast_row("RED", change=-1.0)]
        self.assertEqual([r["symbol"] for r in scanner.pick_fast(rows, "up")], ["GREEN"])

    def test_bearish_requires_red_candle_and_perpetual(self):
        rows = [
            _fast_row("REDPERP", change=-1.0, hist=-1.0, perp=True, direction="down"),
            _fast_row("GREENPERP", change=1.0, hist=-1.0, perp=True, direction="down"),
            _fast_row("REDSPOT", change=-1.0, hist=-1.0, perp=False, direction="down"),
        ]
        self.assertEqual([r["symbol"] for r in scanner.pick_fast(rows, "down")], ["REDPERP"])


@tagged("post_install", "-at_install")
class TestLowVolatility(TransactionCase):
    def test_pegged_range_is_detected(self):
        # RWUSDUSDT: 1.0000-1.0002, ADX 91 hanya derau.
        self.assertTrue(scanner.is_low_volatility({
            "symbol": "RWUSDUSDT", "highPrice": "1.0002",
            "lowPrice": "1.0000", "lastPrice": "1.0001"}))
        self.assertFalse(scanner.is_low_volatility({
            "symbol": "BTCUSDT", "highPrice": "62000",
            "lowPrice": "60000", "lastPrice": "61000"}))
        # field tidak lengkap -> jangan buang simbol
        self.assertFalse(scanner.is_low_volatility({"symbol": "XUSDT"}))
