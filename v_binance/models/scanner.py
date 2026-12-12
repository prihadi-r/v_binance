# -*- coding: utf-8 -*-
"""Logika pemindaian Binance untuk timeframe 6H / 1D / 1W / 1M.

Modul ini sengaja bebas dari Odoo supaya bisa diuji tanpa database: input
berupa dict konfigurasi + klien HTTP, output berupa dict biasa. Lapisan Odoo
(``v_binance.run``) yang menyimpan hasilnya.
"""
from __future__ import annotations

import logging
import time

import requests
from datetime import datetime, timedelta, timezone
from typing import Dict, Iterable, List, Optional

from . import indicators
from .binance_client import DEFAULT_FUTURES_URL, BinanceClient, BinanceError, FuturesClient, parse_kline

_logger = logging.getLogger(__name__)

QUOTE_ASSET = "USDT"

# Stablecoin, fiat, token emas dan token saham: bukan objek analisis teknikal.
EXCLUDED_BASES = frozenset({
    "USDC", "FDUSD", "TUSD", "BUSD", "DAI", "USDP", "AEUR", "EUR", "GBP",
    "USD1", "RLUSD", "USDE", "USDS", "PYUSD", "XUSD", "USDQ", "BFUSD",
    "WBTC", "XAUT", "PAXG", "BUIDL", "FDUSD", "RWUSD",
})

# Aset yang rentang 24 jam-nya di bawah 0.1% praktis dipatok (stablecoin).
# ADX/DI-nya jadi derau: RWUSDUSDT sempat muncul sebagai "bullish ADX 91"
# padahal harganya hanya bergerak 1.0000-1.0002.
MIN_24H_RANGE_PCT = 0.1

# Default mengikuti hasil kalibrasi di REVIEW.md:
# |MACD%| p50 terukur: 6h 0.95, 1d 2.65, 1w 7.9, 1M 12.9 -> batas ~3x p50
# porsi ADX <= 20 pada 1M hanya 6.5% (median 34), jadi band ADX dimatikan di 1M.
DEFAULT_TIMEFRAMES: List[dict] = [
    {"code": "6H", "name": "6 Jam", "sequence": 10, "interval": "6h",
     "limit": 1000, "min_bars": 300, "top_n": 20, "macd_pct_max": 3.0,
     "adx_band": True, "adx_min": 0.0, "adx_max": 25.0, "slope_bars": 1,
     "buffer_s": 15},
    {"code": "1D", "name": "1 Hari", "sequence": 20, "interval": "1d",
     "limit": 1000, "min_bars": 300, "top_n": 20, "macd_pct_max": 7.0,
     "adx_band": True, "adx_min": 0.0, "adx_max": 25.0, "slope_bars": 1,
     "buffer_s": 20},
    {"code": "1W", "name": "1 Minggu", "sequence": 30, "interval": "1w",
     "limit": 1000, "min_bars": 200, "top_n": 30, "macd_pct_max": 18.0,
     "adx_band": True, "adx_min": 0.0, "adx_max": 25.0, "slope_bars": 1,
     "buffer_s": 30},
    {"code": "1M", "name": "1 Bulan", "sequence": 40, "interval": "1M",
     "limit": 1000, "min_bars": 100, "top_n": 40, "macd_pct_max": 35.0,
     "adx_band": False, "adx_min": 0.0, "adx_max": 30.0, "slope_bars": 2,
     "buffer_s": 30},
]

TF_CODES = tuple(tf["code"] for tf in DEFAULT_TIMEFRAMES)
TF_INTERVALS = {"6H": "6h", "1D": "1d", "1W": "1w", "1M": "1M"}


# --------------------------------------------------------------------- waktu
def _to_ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def last_closed_start(code: str, now_utc: datetime) -> datetime:
    """Waktu buka (UTC) candle terakhir yang sudah close untuk sebuah timeframe.

    Binance memakai UTC: 6H pada 00/06/12/18, 1D pada 00:00, 1W dibuka Senin
    00:00, 1M dibuka tanggal 1 00:00.
    """
    now_utc = now_utc.astimezone(timezone.utc)
    if code == "6H":
        current = now_utc.replace(minute=0, second=0, microsecond=0)
        current -= timedelta(hours=current.hour % 6)
        return current - timedelta(hours=6)
    if code == "1D":
        current = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
        return current - timedelta(days=1)
    if code == "1W":
        midnight = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
        monday = midnight - timedelta(days=midnight.weekday())
        return monday - timedelta(days=7)
    if code == "1M":
        first = now_utc.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        if first.month == 1:
            return first.replace(year=first.year - 1, month=12)
        return first.replace(month=first.month - 1)
    raise ValueError(f"timeframe tidak dikenal: {code}")


def next_close(code: str, now_utc: datetime) -> datetime:
    """Waktu buka candle berikutnya (= saat candle berjalan ditutup)."""
    now_utc = now_utc.astimezone(timezone.utc)
    if code == "6H":
        current = now_utc.replace(minute=0, second=0, microsecond=0)
        current -= timedelta(hours=current.hour % 6)
        return current + timedelta(hours=6)
    if code == "1D":
        current = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
        return current + timedelta(days=1)
    if code == "1W":
        midnight = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
        return midnight - timedelta(days=midnight.weekday()) + timedelta(days=7)
    if code == "1M":
        first = now_utc.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        if first.month == 12:
            return first.replace(year=first.year + 1, month=1)
        return first.replace(month=first.month + 1)
    raise ValueError(f"timeframe tidak dikenal: {code}")


# ------------------------------------------------------------------- universe
def is_tradable(symbol: str, quote: str = QUOTE_ASSET) -> bool:
    if not symbol.endswith(quote):
        return False
    base = symbol[: -len(quote)]
    if not base or base in EXCLUDED_BASES:
        return False
    # hindari pasangan aneh seperti "USDTUSDT"
    return base != quote


def is_low_volatility(ticker: dict,
                      min_range_pct: float = MIN_24H_RANGE_PCT) -> bool:
    """True bila rentang high-low 24 jam hampir nol (aset dipatok).

    Data high/low yang tidak lengkap tidak dianggap low-volatility supaya
    simbol normal tidak ikut terbuang saat API mengirim field sebagian.
    """
    try:
        high = float(ticker.get("highPrice") or 0.0)
        low = float(ticker.get("lowPrice") or 0.0)
        last = float(ticker.get("lastPrice") or 0.0)
    except (TypeError, ValueError):
        return False
    if high <= 0 or low <= 0 or last <= 0 or high < low:
        return False
    return (high - low) / last * 100.0 < min_range_pct


def select_universe(tickers: Iterable[dict], top_n: int,
                    quote: str = QUOTE_ASSET) -> List[dict]:
    """Top N pasangan berdasarkan turnover 24 jam."""
    rows = []
    for ticker in tickers:
        symbol = ticker.get("symbol", "")
        if not is_tradable(symbol, quote):
            continue
        try:
            quote_volume = float(ticker.get("quoteVolume") or 0.0)
            last_price = float(ticker.get("lastPrice") or 0.0)
        except (TypeError, ValueError):
            continue
        if quote_volume <= 0:
            continue
        rows.append({"symbol": symbol, "quote_volume": quote_volume,
                     "last_price": last_price})
    rows.sort(key=lambda item: item["quote_volume"], reverse=True)
    return rows[:top_n]


# -------------------------------------------------------------------- metrik
def candle_series(candles: List[dict]) -> dict:
    """Indikator dihitung sekali untuk seluruh seri (EMA/RMA bersifat kausal)."""
    closes = [c["close"] for c in candles]
    highs = [c["high"] for c in candles]
    lows = [c["low"] for c in candles]
    return {
        "closes": closes,
        "macd": indicators.macd(closes),
        "dmi": indicators.dmi(highs, lows, closes),
        "turnover_30": _turnover_window(candles, 30),
    }


def _turnover_window(candles: List[dict], window: int) -> float:
    tail = candles[-window:] if window else candles
    return sum(c.get("quote_volume", 0.0) for c in tail)


def evaluate_at(series: dict, cfg: dict, index: int) -> Optional[dict]:
    """Nilai indikator pada ``index`` + keputusan lolos/tidak.

    Mengembalikan ``None`` bila bar belum matang (warm-up belum selesai).
    """
    closes = series["closes"]
    if not closes:
        return None
    if index < 0:
        index += len(closes)
    if not 0 <= index < len(closes):
        return None

    slack = max(1, int(cfg.get("slope_bars") or 1))
    reference = index - slack
    if reference < 0:
        return None

    macd_line = series["macd"]["macd"]
    macd_signal = series["macd"]["signal"]
    adx = series["dmi"]["adx"]
    plus_di = series["dmi"]["plus_di"]
    minus_di = series["dmi"]["minus_di"]

    values = (macd_line[index], macd_signal[index], macd_signal[reference],
              adx[index], adx[reference])
    if any(value is None for value in values):
        return None

    close = closes[index]
    macd_value = macd_line[index]
    macd_pct = 100.0 * macd_value / close if close else 0.0

    signal_up = macd_signal[index] > macd_signal[reference]
    adx_up = adx[index] > adx[reference]
    macd_ok = abs(macd_pct) <= float(cfg["macd_pct_max"])
    if cfg.get("adx_band"):
        adx_ok = float(cfg["adx_min"]) <= adx[index] <= float(cfg["adx_max"])
    else:
        adx_ok = True

    # ---- crossing: ADX menembus 20 dari bawah, MACD menembus 0 ------------
    lookback = int(cfg.get("cross_lookback") or 3)

    def _bars_ago_up_adx():
        for back in range(0, lookback + 1):
            i = index - back
            if i < 1:
                break
            if adx[i] is None or adx[i - 1] is None:
                continue
            if adx[i] >= ADX_CROSS_LEVEL > (adx[i - 1] or 0) and adx[i] > adx[i - 1]:
                return back
        return -1

    def _bars_ago_zero(direction):
        for back in range(0, lookback + 1):
            i = index - back
            if i < 1:
                break
            cur, prev = macd_line[i], macd_line[i - 1]
            if cur is None or prev is None:
                continue
            if direction > 0 and cur > 0 >= prev:
                return back
            if direction < 0 and cur < 0 <= prev:
                return back
        return -1

    hist = macd_line[index] - macd_signal[index]
    adx_above3 = (index >= 2
                  and all((adx[index - k] or 0.0) >= ADX_CROSS_LEVEL for k in range(3)))
    macd_above3 = (index >= 2
                   and all((macd_line[index - k] or 0.0) > 0 for k in range(3)))
    macd_below3 = (index >= 2
                   and all((macd_line[index - k] or 0.0) < 0 for k in range(3)))
    return {
        "close": close,
        "macd": macd_value,
        "macd_pct": macd_pct,
        "macd_signal": macd_signal[index],
        "macd_prev": macd_line[index - 1],
        "hist": hist,
        "hist_prev": (macd_line[index - 1] - macd_signal[index - 1]
                      if macd_signal[index - 1] is not None else 0.0),
        "adx": adx[index],
        "adx_prev": adx[index - 1],
        "adx_above3": adx_above3,
        "macd_above3": macd_above3,
        "macd_below3": macd_below3,
        "adx_cross_up_bars": _bars_ago_up_adx(),
        "macd_cross_up_bars": _bars_ago_zero(1),
        "macd_cross_down_bars": _bars_ago_zero(-1),
        "plus_di": plus_di[index],
        "plus_di_prev": plus_di[index - 1],
        "minus_di": minus_di[index],
        "minus_di_prev": minus_di[index - 1],
        "signal_up": bool(signal_up),
        "adx_up": bool(adx_up),
        "macd_ok": bool(macd_ok),
        "adx_ok": bool(adx_ok),
        "matched": bool(signal_up and adx_up and macd_ok and adx_ok),
        "turnover_m": series["turnover_30"] / 1e6,
    }


# ---------------------------------------------------------------------- scan
def closed_candles(raw_klines: List[list], now_ms: int) -> List[dict]:
    """Baris klines -> candle yang sudah close saja (tidak ada repaint)."""
    candles = []
    for raw in raw_klines:
        candle = parse_kline(raw)
        if candle["close_time"] < now_ms:
            candles.append(candle)
    return candles


def scan_symbol(client: BinanceClient, symbol: str, cfg: dict,
                now_ms: int) -> dict:
    """Ambil candle, hitung, evaluasi. Tidak pernah melempar: error jadi status."""
    try:
        raw = client.klines(symbol, cfg["interval"], int(cfg["limit"]))
    except BinanceError as exc:
        return {"symbol": symbol, "status": "error", "note": str(exc)[:255]}
    candles = closed_candles(raw, now_ms)
    if len(candles) < int(cfg["min_bars"]):
        return {"symbol": symbol, "status": "skipped",
                "bars": len(candles),
                "note": f"riwayat {len(candles)} bar < minimal {cfg['min_bars']}"}
    series = candle_series(candles)
    metrics = evaluate_at(series, cfg, -1)
    if metrics is None:
        return {"symbol": symbol, "status": "skipped", "bars": len(candles),
                "note": "warm-up indikator belum selesai"}
    metrics.update({"symbol": symbol, "status": "ok", "bars": len(candles)})
    return metrics


def scan(client: BinanceClient, cfg: dict, now_ms: int,
         top_n: int | None = None, symbols: List[str] | None = None) -> dict:
    """Satu putaran scan untuk satu timeframe.

    ``symbols`` (opsional) membatasi universe; default dari turnover 24 jam.
    """
    started = time.time()
    universe = []
    if symbols:
        for symbol in symbols:
            universe.append({"symbol": symbol, "quote_volume": 0.0,
                             "last_price": 0.0})
    else:
        tickers = client.tickers_24h()
        universe = select_universe(tickers, int(top_n or cfg["top_n"]))

    rows, errors = [], []
    for item in universe:
        result = scan_symbol(client, item["symbol"], cfg, now_ms)
        result["vol_24h_m"] = (item.get("quote_volume") or 0.0) / 1e6
        rows.append(result)
        if result["status"] != "ok":
            errors.append(result)

    ok_rows = [row for row in rows if row["status"] == "ok"]
    return {
        "rows": rows,
        "ok": ok_rows,
        "matched": [row for row in ok_rows if row["matched"]],
        "skipped": errors,
        "duration": time.time() - started,
    }


def backfill(client: BinanceClient, cfg: dict, now_ms: int, candles_count: int,
             top_n: int | None = None,
             symbols: List[str] | None = None,
             end_ms: int | None = None) -> Dict[int, List[dict]]:
    """Simulasikan kondisi untuk ``candles_count`` candle terakhir yang sudah close.

    Dipakai agar grafik langsung punya deret waktu, bukan satu titik. Hasil:
    ``{open_time_ms: [row, ...]}``.
    """
    if symbols:
        universe = [{"symbol": s, "quote_volume": 0.0} for s in symbols]
    else:
        tickers = client.tickers_24h()
        universe = select_universe(tickers, int(top_n or cfg["top_n"]))

    snapshots: Dict[int, List[dict]] = {}
    for item in universe:
        try:
            raw = client.klines(item["symbol"], cfg["interval"],
                                int(cfg["limit"]))
        except BinanceError as exc:
            _logger.warning("backfill %s: %s", item["symbol"], exc)
            continue
        closed = closed_candles(raw, now_ms)
        if len(closed) < int(cfg["min_bars"]):
            continue
        series = candle_series(closed)
        start = max(0, len(closed) - int(candles_count))
        for index in range(start, len(closed)):
            metrics = evaluate_at(series, cfg, index)
            if metrics is None:
                continue
            if end_ms is not None and closed[index]["open_time"] >= end_ms:
                continue
            metrics.update({
                "symbol": item["symbol"],
                "status": "ok",
                "bars": index + 1,
                "vol_24h_m": (item.get("quote_volume") or 0.0) / 1e6,
            })
            snapshots.setdefault(closed[index]["open_time"], []).append(metrics)
    return snapshots


# ----------------------------------------------------------------- tren 7 hari
PRODUCT_URL = ("https://www.binance.com/bapi/asset/v2/public/asset-service/"
               "product/get-products?includeEtf=true")


def fetch_stock_bases(timeout: int = 20) -> set:
    """Base asset yang merupakan token saham/ETF (tag ``bStocks``).

    Binance tidak menandai ini di API pasar, jadi daftarnya diambil dari API
    produk. Mengembalikan set kosong bila gagal (pemanggil memakai cache).
    """
    try:
        response = requests.get(
            PRODUCT_URL, timeout=timeout,
            headers={"Accept": "application/json",
                     "User-Agent": "v_binance-odoo/1.0"})
        response.raise_for_status()
        payload = response.json()
    except Exception:  # noqa: BLE001 - tanpa daftar stok pun tetap jalan
        _logger.warning("v_binance: gagal mengambil daftar token saham")
        return set()
    bases = set()
    for item in payload.get("data") or []:
        if "bStocks" in (item.get("tags") or []):
            base = item.get("b") or ""
            if base:
                bases.add(base)
    return bases


ADX_CROSS_LEVEL = 20.0
TREND_PERIOD = 7          # jumlah candle harian untuk perhitungan perubahan
TREND_MIN_BARS = 30       # riwayat minimum agar koin layak diperingkat


def trend_snapshot(client: BinanceClient, end_date, min_turnover: float = 1_000_000.0,
                   top_n: int = 50, max_workers: int = 8,
                   excluded_bases: Iterable[str] = (),
                   perpetual_symbols: set | None = None,
                   losers_perpetual_only: bool = True) -> dict:
    """Peringkat perubahan harga ``TREND_PERIOD`` hari, berakhir di ``end_date``.

    Kandidat: pair USDT yang tidak masuk daftar hitam, turnover 24 jam >=
    ``min_turnover``, dan punya >= ``TREND_MIN_BARS`` candle harian.
    Hasil: ``{"date": date, "rows": [...]}`` dengan ``side`` gainer/loser dan
    ``rank`` 1..top_n per sisi.
    """
    from concurrent.futures import ThreadPoolExecutor

    end_ms = int((datetime.combine(end_date, datetime.min.time())
                  .replace(tzinfo=timezone.utc) + timedelta(days=1)).timestamp() * 1000)
    now_ms = client.server_time_ms()

    tickers = client.tickers_24h()
    candidates = []
    for ticker in tickers:
        symbol = ticker.get("symbol", "")
        if not is_tradable(symbol):
            continue
        if symbol[:-len(QUOTE_ASSET)] in excluded_bases:
            continue
        if is_low_volatility(ticker):
            continue
        try:
            volume = float(ticker.get("quoteVolume") or 0.0)
        except (TypeError, ValueError):
            continue
        if volume >= min_turnover:
            candidates.append({"symbol": symbol, "quote_volume": volume})

    def work(item):
        try:
            raw = client.klines(item["symbol"], "1d", 40)
        except BinanceError:
            return None
        closed = [parse_kline(r) for r in raw
                  if int(r[6]) < now_ms and int(r[0]) < end_ms]
        if len(closed) < TREND_MIN_BARS:
            return None
        closes = [c["close"] for c in closed]
        first, last = closes[-1 - TREND_PERIOD], closes[-1]
        if first <= 0:
            return None
        return {
            "symbol": item["symbol"],
            "is_perpetual": bool(perpetual_symbols
                                 and item["symbol"] in perpetual_symbols),
            "change_pct": (last / first - 1.0) * 100.0,
            "close_first": first,
            "close_last": last,
            "bars": len(closed),
            "vol_24h_m": item["quote_volume"] / 1e6,
        }

    rows = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        for result in pool.map(work, candidates):
            if result:
                rows.append(result)

    rows.sort(key=lambda r: r["change_pct"], reverse=True)
    gainers = rows[:top_n]
    # Satu simbol tidak boleh muncul di dua sisi: tabel v_binance.trend punya
    # UNIQUE(date, symbol_id), jadi baris ganda akan menggagalkan snapshot.
    # "Loser" juga harus benar-benar turun, bukan sekadar sisa daftar.
    gainer_symbols = {row["symbol"] for row in gainers}
    pool = [r for r in rows if r["symbol"] not in gainer_symbols]
    if losers_perpetual_only and perpetual_symbols:
        pool = [r for r in pool if r["is_perpetual"]]
    losers = sorted((r for r in pool if r["change_pct"] < 0),
                    key=lambda r: r["change_pct"])[:top_n]

    for position, row in enumerate(gainers, start=1):
        row.update({"side": "gainer", "rank": position})
    for position, row in enumerate(losers, start=1):
        row.update({"side": "loser", "rank": position})

    return {"date": end_date, "rows": gainers + losers, "all": rows,
            "candidates": len(candidates), "evaluated": len(rows)}


# ------------------------------------------------- sinyal tren kuat (multi-TF)
STRONG_TIMEFRAMES = ("6H", "1D", "1W")
STRONG_INTERVALS = {"6H": "6h", "1D": "1d", "1W": "1w"}

# Aturan sinyal kuat 1D: 3 candle harian searah + konfirmasi 4H.
STRONG_1D_TIMEFRAMES = ("4H", "1D")
STRONG_1D_INTERVALS = {"4H": "4h", "1D": "1d"}


def _strong_candidates(client: BinanceClient, min_turnover: float,
                       universe: int, excluded_bases: Iterable[str],
                       futures_client: "BinanceClient | None") -> List[tuple]:
    """Universe spot + perpetual untuk sinyal kuat, urut turnover 24 jam.

    Mengembalikan ``(symbol, volume, is_perpetual, client)``. Perpetual
    diutamakan bila simbol yang sama tersedia di spot dan futures.
    """
    pool = {}
    for ticker in client.tickers_24h():
        symbol = ticker.get("symbol", "")
        if not is_tradable(symbol):
            continue
        if symbol[:-len(QUOTE_ASSET)] in excluded_bases:
            continue
        if is_low_volatility(ticker):
            continue
        try:
            volume = float(ticker.get("quoteVolume") or 0.0)
        except (TypeError, ValueError):
            continue
        if volume >= min_turnover:
            pool[symbol] = (symbol, volume, False, client)
    if futures_client is not None:
        try:
            perps = futures_client.perpetual_symbols()
            for ticker in futures_client.tickers_24h():
                symbol = ticker.get("symbol", "")
                if symbol not in perps or not is_tradable(symbol):
                    continue
                if symbol[:-len(QUOTE_ASSET)] in excluded_bases:
                    continue
                if is_low_volatility(ticker):
                    continue
                try:
                    volume = float(ticker.get("quoteVolume") or 0.0)
                except (TypeError, ValueError):
                    continue
                if volume >= min_turnover:
                    pool[symbol] = (symbol, volume, True, futures_client)
        except BinanceError as exc:  # futures opsional
            _logger.warning("v_binance: futures tidak tersedia (%s)", exc)
    return sorted(pool.values(), key=lambda item: -item[1])[:universe]


def strong_scan(client: BinanceClient, lookback: int = 5,
                min_turnover: float = 5_000_000.0, universe: int = 120,
                excluded_bases: Iterable[str] = (), max_workers: int = 8,
                futures_client: "BinanceClient | None" = None) -> List[dict]:
    """Kandidat sinyal kuat: arah DI harus sama di 6H, 1D, dan 1W.

    Untuk setiap TF dihitung apakah keempat kriteria terpenuhi:
    ADX menembus 20 dari bawah (``lookback`` bar), arah DI, garis MACD menembus 0,
    dan warna histogram. Hasil berisi skor 0-12 dan jumlah TF yang lolos penuh.
    """
    from concurrent.futures import ThreadPoolExecutor

    now_ms = client.server_time_ms()
    candidates = _strong_candidates(client, min_turnover, universe,
                                    excluded_bases, futures_client)

    cfg = {"macd_pct_max": 1e9, "adx_band": False, "adx_min": 0.0,
           "adx_max": 100.0, "slope_bars": 1, "cross_lookback": lookback}

    def work(item):
        symbol, _volume, is_perp, source = item
        flags = {}
        daily = []
        for code in STRONG_TIMEFRAMES:
            try:
                raw = source.klines(symbol, STRONG_INTERVALS[code], 300)
            except BinanceError:
                continue
            closed = [parse_kline(r) for r in raw if int(r[6]) < now_ms]
            if len(closed) < 120:
                continue
            if code == "1D":
                daily = closed[-3:]
            metrics = evaluate_at(candle_series(closed), cfg, -1)
            if metrics:
                opened = datetime.fromtimestamp(
                    closed[-1]["open_time"] / 1000, timezone.utc)
                metrics["date"] = opened.date()
                metrics["candle_time"] = opened.replace(tzinfo=None)
                flags[code] = metrics
        if len(flags) != len(STRONG_TIMEFRAMES):
            return None

        def conditions(metrics, direction):
            # ADX kuat bila: menembus 20 dari bawah ATAU >= 20 pada 3 bar terakhir.
            adx_ok = bool(metrics["adx_above3"] or metrics["adx_cross_up_bars"] >= 0)
            # MACD > signal  <=>  histogram positif (hijau).
            if direction == "up":
                return [adx_ok,
                        metrics["plus_di"] > metrics["minus_di"],
                        metrics["hist"] > 0]
            return [adx_ok,
                    metrics["plus_di"] < metrics["minus_di"],
                    metrics["hist"] < 0]

        # 3 candle harian terakhir harus searah (hijau semua / merah semua)
        dir3 = ["G" if c["close"] >= c["open"] else "R" for c in daily]
        row = {"symbol": symbol, "flags": {}, "tf": {},
               "is_perpetual": is_perp,
               "dir3": ",".join(dir3),
               "dir3_up": len(daily) == 3 and all(x == "G" for x in dir3),
               "dir3_down": len(daily) == 3 and all(x == "R" for x in dir3)}
        for direction in ("up", "down"):
            scores = {code: conditions(m, direction) for code, m in flags.items()}
            row["tf"][direction] = {
                code: {"adx_ok": c[0], "di": c[1], "hist": c[2],
                       "adx_strong": (flags[code]["adx"] >= 20.0
                                      and flags[code]["adx"] > (flags[code]["adx_prev"] or 0.0)),
                       "full": all(c)}
                for code, c in scores.items()
            }
            row["flags"][direction] = {
                "score": sum(sum(1 for c in conds if c) for conds in scores.values()),
                "full": sum(1 for conds in scores.values() if all(conds)),
                "detail": " ".join("%s:%s" % (code, "Y" if all(scores[code]) else "-")
                                   for code in STRONG_TIMEFRAMES),
            }
        row["di_aligned"] = {
            "up": all(m["plus_di"] > m["minus_di"] for m in flags.values()),
            "down": all(m["plus_di"] < m["minus_di"] for m in flags.values()),
        }
        base = flags["1D"]
        row.update({"adx": base["adx"], "plus_di": base["plus_di"],
                    "minus_di": base["minus_di"], "macd": base["macd"],
                    "hist": base["hist"], "turnover": item[1],
                    "date": base.get("date"),
                    "tf_metrics": {code: {"adx": m["adx"], "hist": m["hist"],
                                          "date": m.get("date"),
                                          "candle_time": m.get("candle_time")}
                                   for code, m in flags.items()}})
        return row

    results = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        for row in pool.map(work, candidates):
            if row:
                results.append(row)
    return results


def rank_strong(rows: List[dict], direction: str, top: int = 5,
                required: int = 0, mode: str = "entry",
                entry_tf: str = "1D") -> List[dict]:
    """Pilih ``top`` kandidat untuk satu arah.

    ``mode``:
      * ``entry``  - TF entry (default 1D) harus memenuhi keempat kriteria,
                     TF lain cukup searah (DI + histogram).
      * ``strict`` - keempat kriteria harus terpenuhi di semua TF.
      * ``trend``  - tren berjalan: ADX >= 20 & naik, MACD di sisi arah,
                     histogram searah, DI searah di semua TF (tanpa syarat tembus).
      * ``loose``  - DI searah di tiga TF, ADX 1D >= 20, MACD 1D di sisi arah
                     (tanpa syarat tembusan dan tanpa histogram).
    """
    picked = [row for row in rows if row["di_aligned"][direction]]
    picked = [row for row in picked
              if row.get("dir3_up" if direction == "up" else "dir3_down")]
    if direction == "down":
        # downtrend hanya untuk aset yang punya pasar perpetual
        picked = [row for row in picked if row.get("is_perpetual")]

    if mode == "strict":
        picked = [row for row in picked
                  if all(row["tf"][direction][code]["full"] for code in STRONG_TIMEFRAMES)]
    elif mode == "entry":
        picked = [row for row in picked
                  if row["tf"][direction][entry_tf]["full"]
                  and all(row["tf"][direction][code]["di"] and
                          row["tf"][direction][code]["hist"]
                          for code in STRONG_TIMEFRAMES)]
    elif mode == "trend":
        picked = [row for row in picked
                  if all(row["tf"][direction][code]["di"] and
                         row["tf"][direction][code]["hist"]
                         for code in STRONG_TIMEFRAMES)
                  and row["tf"][direction][entry_tf]["adx_strong"]]
    elif mode == "loose":
        # tren berjalan tanpa syarat tembusan: ADX >= 20 dan MACD di sisi arah
        picked = [row for row in picked
                  if (row["adx"] or 0.0) >= 20.0
                  and ((row["macd"] or 0.0) > 0 if direction == "up"
                       else (row["macd"] or 0.0) < 0)]
    if required > 0:
        picked = [row for row in picked
                  if row["flags"][direction]["full"] >= required]
    picked.sort(key=lambda row: (row["flags"][direction]["full"],
                                 row["flags"][direction]["score"],
                                 row["adx"] or 0.0), reverse=True)
    return picked[:top]


# --------------------------------------- sinyal kuat 1D + konfirmasi 4H
def strong_1d_scan(client: BinanceClient, lookback: int = 5,
                   min_turnover: float = 1_000_000.0, universe: int = 200,
                   excluded_bases: Iterable[str] = (), max_workers: int = 8,
                   futures_client: "BinanceClient | None" = None) -> List[dict]:
    """Sinyal kuat 1D: tiga candle harian searah, dikonfirmasi 4H.

    Syarat per arah:
      * tiga candle harian terakhir semuanya hijau (up) atau merah (down);
      * 4H searah: ``+DI > -DI`` dan histogram > 0 (up), kebalikannya (down).

    ADX/DI/histogram 1D tetap dihitung dan disimpan untuk ditampilkan, tetapi
    bukan syarat. Peringkat memakai ADX 4H tertinggi (lihat rank_strong_1d).
    """
    from concurrent.futures import ThreadPoolExecutor

    now_ms = client.server_time_ms()
    candidates = _strong_candidates(client, min_turnover, universe,
                                    excluded_bases, futures_client)
    cfg = {"macd_pct_max": 1e9, "adx_band": False, "adx_min": 0.0,
           "adx_max": 100.0, "slope_bars": 1, "cross_lookback": lookback}

    def work(item):
        symbol, _volume, is_perp, source = item
        try:
            raw_daily = source.klines(symbol, STRONG_1D_INTERVALS["1D"], 300)
            raw_four = source.klines(symbol, STRONG_1D_INTERVALS["4H"], 300)
        except BinanceError:
            return None
        daily = [parse_kline(r) for r in raw_daily if int(r[6]) < now_ms]
        four = [parse_kline(r) for r in raw_four if int(r[6]) < now_ms]
        # 120 candle 4H = 20 hari; cukup untuk MACD/ADX matang.
        if len(four) < 120 or len(daily) < 3:
            return None
        m4 = evaluate_at(candle_series(four), cfg, -1)
        if not m4:
            return None
        m1 = evaluate_at(candle_series(daily), cfg, -1) or {}

        last_three = daily[-3:]
        dir3 = ["G" if c["close"] >= c["open"] else "R" for c in last_three]
        dir3_up = len(dir3) == 3 and all(x == "G" for x in dir3)
        dir3_down = len(dir3) == 3 and all(x == "R" for x in dir3)

        def conditions(metrics, direction):
            adx_ok = bool(metrics["adx_above3"]
                          or metrics["adx_cross_up_bars"] >= 0)
            if direction == "up":
                return [adx_ok, metrics["plus_di"] > metrics["minus_di"],
                        metrics["hist"] > 0]
            return [adx_ok, metrics["plus_di"] < metrics["minus_di"],
                    metrics["hist"] < 0]

        opened_4h = datetime.fromtimestamp(four[-1]["open_time"] / 1000, timezone.utc)
        opened_1d = datetime.fromtimestamp(daily[-1]["open_time"] / 1000, timezone.utc)
        row = {
            "symbol": symbol,
            "is_perpetual": is_perp,
            "dir3": ",".join(dir3),
            "dir3_up": dir3_up,
            "dir3_down": dir3_down,
            "candle_4h": opened_4h.replace(tzinfo=None),
            "candle_1d": opened_1d.date(),
            # metrik 4H: syarat konfirmasi + peringkat
            "adx": m4["adx"], "plus_di": m4["plus_di"],
            "minus_di": m4["minus_di"], "macd": m4["macd"],
            "hist": m4["hist"],
            # metrik 1D: hanya untuk ditampilkan
            "adx_1d": m1.get("adx") or 0.0,
            "plus_di_1d": m1.get("plus_di") or 0.0,
            "minus_di_1d": m1.get("minus_di") or 0.0,
            "macd_1d": m1.get("macd") or 0.0,
            "hist_1d": m1.get("hist") or 0.0,
            "tf": {}, "flags": {},
        }
        for direction in ("up", "down"):
            conds = conditions(m4, direction)
            dir_ok = dir3_up if direction == "up" else dir3_down
            aligned = conds[1] and conds[2]
            row["tf"][direction] = {
                "4H": {"adx_ok": conds[0], "di": conds[1], "hist": conds[2],
                       "full": all(conds)},
                "1D": {"dir3": dir_ok},
            }
            row["flags"][direction] = {
                # 3 kondisi 4H + 1 kondisi 3 candle harian
                "score": sum(1 for c in conds if c) + (1 if dir_ok else 0),
                "full": (1 if dir_ok else 0) + (1 if aligned else 0),
                "detail": "4H:%s 1D:%s" % (
                    "Y" if aligned else "-",
                    ",".join(dir3) if dir_ok else "-"),
            }
        return row

    results = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        for row in pool.map(work, candidates):
            if row:
                results.append(row)
    return results


def rank_strong_1d(rows: List[dict], direction: str, top: int = 5,
                   require_4h_adx: bool = False) -> List[dict]:
    """Pilih ``top`` sinyal 1D+4H satu arah, urut ADX 4H tertinggi.

    ``require_4h_adx`` menambah syarat ADX 4H kuat (tembus 20 / ≥20 tiga bar);
    default hanya arah DI dan histogram 4H yang harus searah.
    """
    flag = "dir3_up" if direction == "up" else "dir3_down"
    picked = [row for row in rows if row.get(flag)]
    if direction == "down":
        # downtrend hanya untuk aset yang punya pasar perpetual
        picked = [row for row in picked if row.get("is_perpetual")]
    picked = [row for row in picked
              if row["tf"][direction]["4H"]["di"]
              and row["tf"][direction]["4H"]["hist"]]
    if require_4h_adx:
        picked = [row for row in picked
                  if row["tf"][direction]["4H"]["adx_ok"]]
    picked.sort(key=lambda row: row["adx"] or 0.0, reverse=True)
    return picked[:top]


def futures_client(env, timeout: int | None = None) -> FuturesClient:
    """Klien futures dari parameter (opsional; error ditangani pemanggil)."""
    params = env["ir.config_parameter"].sudo()
    base_url = params.get_param("v_binance.futures_base_url", DEFAULT_FUTURES_URL)
    if timeout is None:
        try:
            timeout = int(params.get_param("v_binance.timeout", 20) or 20)
        except (TypeError, ValueError):
            timeout = 20
    return FuturesClient(base_url=base_url or DEFAULT_FUTURES_URL, timeout=timeout)


def perpetual_symbols(env) -> set:
    """Set simbol perpetual USDT; kosong bila futures tidak dapat diakses."""
    try:
        client = futures_client(env)
        return client.perpetual_symbols()
    except BinanceError:
        return set()


# ------------------------------------------------- sinyal cepat (satu TF, 15M)
def fast_scan(client: BinanceClient, interval: str = "15m", lookback: int = 5,
              min_turnover: float = 1_000_000.0, universe: int = 200,
              min_bars: int = 200, excluded_bases: Iterable[str] = (),
              max_workers: int = 10,
              futures_client: "BinanceClient | None" = None) -> List[dict]:
    """Sinyal bullish/bearish pada candle terakhir satu timeframe (default 15M).

    Syarat:
      * ADX menembus 20 dari bawah ATAU >= 20 pada 3 bar terakhir
      * arah DI sesuai arah sinyal
      * histogram MACD searah (MACD di atas/bawah signal)
      * candle terakhir yang sudah close harus searah (hijau untuk bull,
        merah untuk bear) supaya sinyal tidak berlawanan dengan chart.
    """
    from concurrent.futures import ThreadPoolExecutor

    now_ms = client.server_time_ms()
    pool = {}
    for ticker in client.tickers_24h():
        symbol = ticker.get("symbol", "")
        if not is_tradable(symbol) or symbol[:-len(QUOTE_ASSET)] in excluded_bases:
            continue
        if is_low_volatility(ticker):
            continue
        try:
            volume = float(ticker.get("quoteVolume") or 0.0)
        except (TypeError, ValueError):
            continue
        if volume >= min_turnover:
            pool[symbol] = (symbol, volume, False, client)
    if futures_client is not None:
        try:
            perps = futures_client.perpetual_symbols()
            for ticker in futures_client.tickers_24h():
                symbol = ticker.get("symbol", "")
                if symbol not in perps or not is_tradable(symbol):
                    continue
                if symbol[:-len(QUOTE_ASSET)] in excluded_bases:
                    continue
                if is_low_volatility(ticker):
                    continue
                try:
                    volume = float(ticker.get("quoteVolume") or 0.0)
                except (TypeError, ValueError):
                    continue
                if volume >= min_turnover:
                    pool[symbol] = (symbol, volume, True, futures_client)
        except BinanceError:
            pass
    candidates = sorted(pool.values(), key=lambda item: -item[1])[:universe]

    cfg = {"macd_pct_max": 1e9, "adx_band": False, "adx_min": 0.0,
           "adx_max": 100.0, "slope_bars": 1, "cross_lookback": lookback}

    def work(item):
        symbol, volume, is_perp, source = item
        try:
            raw = source.klines(symbol, interval, 300)
        except BinanceError:
            return None
        closed = [parse_kline(r) for r in raw if int(r[6]) < now_ms]
        if len(closed) < min_bars:
            return None
        metrics = evaluate_at(candle_series(closed), cfg, -1)
        if not metrics:
            return None
        opened = datetime.fromtimestamp(closed[-1]["open_time"] / 1000, timezone.utc)
        last = closed[-1]
        change = ((last["close"] / last["open"] - 1.0) * 100.0) if last["open"] else 0.0
        return {
            "symbol": symbol, "is_perpetual": is_perp, "volume": volume,
            "change_pct": change,
            "candle_time": opened.replace(tzinfo=None),
            "adx": metrics["adx"], "plus_di": metrics["plus_di"],
            "minus_di": metrics["minus_di"], "macd": metrics["macd"],
            "macd_signal": metrics["macd_signal"], "hist": metrics["hist"],
            "adx_ok": bool(metrics["adx_above3"] or metrics["adx_cross_up_bars"] >= 0),
        }

    rows = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool_exec:
        for row in pool_exec.map(work, candidates):
            if row:
                rows.append(row)
    return rows


def pick_fast(rows: List[dict], direction: str, top: int = 5) -> List[dict]:
    """Ambil ``top`` sinyal satu arah dari hasil :func:`fast_scan`.

    Candle terakhir harus searah: hijau (close > open) untuk bullish, merah
    (close < open) untuk bearish. Tanpa syarat ini, DI/MACD yang tertinggal
    bisa memberi "bullish" pada candle merah yang sedang turun.
    """
    picked = [r for r in rows if r["adx_ok"]]
    if direction == "up":
        picked = [r for r in picked
                  if r["plus_di"] > r["minus_di"] and r["hist"] > 0
                  and (r.get("change_pct") or 0.0) > 0.0]
    else:
        picked = [r for r in picked
                  if r["plus_di"] < r["minus_di"] and r["hist"] < 0
                  and (r.get("change_pct") or 0.0) < 0.0
                  and r["is_perpetual"]]
    picked.sort(key=lambda r: r["adx"] or 0.0, reverse=True)
    return picked[:top]
