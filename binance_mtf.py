#!/usr/bin/env python3
"""
Binance multi-timeframe scanner - 6H / 1D / 1W / 1M only.

Perbaikan atas binance.py (lihat REVIEW.md untuk daftar temuan):
  * candle terakhir yang belum close dibuang (tidak ada repaint)
  * MACD dinormalisasi ke % harga -> ambang bisa dipakai lintas TF & lintas aset
  * ADX: band per-TF + slope k-bar, bukan 1-bar
  * scheduler berbasis kalender UTC (1W = Senin 00:00, 1M = tgl 1 00:00)
  * warm-up minimum per-TF, jam server Binance, retry/backoff
"""
from __future__ import annotations

import time
from calendar import monthrange
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE_URL = "https://data-api.binance.vision"
TOP_N = 20
QUOTE_ASSET = "USDT"

# --- konfigurasi per timeframe -------------------------------------------------
# macd_pct: ambang |MACD| dalam persen harga (skala bebas), dari distribusi
#           p50 |MACD%| 6h=0.95 1d=2.65 1w=7.9 1M=12.9  -> dipakai ~k*median
# adx_band: porsi bar dengan ADX <= batas atas di 20 hanya 6.5% pada 1M,
#           jadi 1M dilonggarkan; None = gate ADX dimatikan
TF_CONFIG: dict[str, dict] = {
    "6h": dict(interval="6h", limit=1000, min_bars=300, macd_pct=3.0,
               adx_band=(0.0, 25.0), slope_bars=1),
    "1d": dict(interval="1d", limit=1000, min_bars=300, macd_pct=7.0,
               adx_band=(0.0, 25.0), slope_bars=1),
    "1w": dict(interval="1w", limit=1000, min_bars=200, macd_pct=18.0,
               adx_band=(0.0, 25.0), slope_bars=1),
    # 1M: ~112 bar untuk BTC, alt coin jauh lebih pendek -> jangan gate ADX,
    # slope 2 bar, band lebar
    "1M": dict(interval="1M", limit=1000, min_bars=100, macd_pct=35.0,
               adx_band=None, slope_bars=2),
}

# stablecoin / tokenized / fiat yang sering menyelinap ke top volume
EXCLUDED_BASES = {
    "USDC", "FDUSD", "TUSD", "BUSD", "DAI", "USDP", "AEUR", "EUR", "GBP",
    "USD1", "RLUSD", "USDE", "USDS", "PYUSD", "XUSD", "USDQ", "BFUSD",
    "WBTC", "XAUT", "PAXG",
}

_session = requests.Session()
_session.mount("https://", HTTPAdapter(max_retries=Retry(
    total=4, backoff_factor=0.6,
    status_forcelist=(429, 418, 500, 502, 503, 504),
    allowed_methods=frozenset({"GET"}),
    respect_retry_after_header=True,
)))

_server_offset_ms = 0.0


def sync_clock() -> float:
    """Selisih jam lokal vs jam server Binance (ms). Batas candle memakai UTC server."""
    global _server_offset_ms
    try:
        r = _session.get(f"{BASE_URL}/api/v3/time", timeout=10)
        r.raise_for_status()
        _server_offset_ms = float(r.json()["serverTime"]) - time.time() * 1000.0
    except Exception:
        _server_offset_ms = 0.0
    return _server_offset_ms


def server_now() -> datetime:
    return datetime.fromtimestamp((time.time() * 1000.0 + _server_offset_ms) / 1000.0, tz=timezone.utc)


def get_top_volume_symbols(top_n: int = TOP_N) -> list[dict]:
    r = _session.get(f"{BASE_URL}/api/v3/ticker/24hr", timeout=15)
    r.raise_for_status()
    out = [
        {"symbol": t["symbol"],
         "quote_volume": float(t["quoteVolume"]),
         "last_price": float(t["lastPrice"])}
        for t in r.json()
        if t["symbol"].endswith(QUOTE_ASSET)
        and t["symbol"][: -len(QUOTE_ASSET)] not in EXCLUDED_BASES
    ]
    out.sort(key=lambda x: x["quote_volume"], reverse=True)
    return out[:top_n]


_COLS = ["open_time", "open", "high", "low", "close", "volume", "close_time",
         "quote_volume", "trades", "taker_base_vol", "taker_quote_vol", "ignore"]


def fetch_klines(symbol: str, interval: str, limit: int) -> pd.DataFrame:
    r = _session.get(f"{BASE_URL}/api/v3/klines",
                     params={"symbol": symbol, "interval": interval, "limit": limit},
                     timeout=20)
    r.raise_for_status()
    df = pd.DataFrame(r.json(), columns=_COLS)
    for c in ("open", "high", "low", "close", "volume", "quote_volume"):
        df[c] = df[c].astype(float)
    df["open_time"] = pd.to_datetime(df["open_time"].astype("int64"), unit="ms", utc=True)
    df["close_time"] = pd.to_datetime(df["close_time"].astype("int64"), unit="ms", utc=True)
    # buang candle yang belum close -> tidak ada repaint
    now = pd.Timestamp(server_now())
    df = df[df["close_time"] < now].reset_index(drop=True)
    return df[["open_time", "close_time", "open", "high", "low", "close", "volume", "quote_volume"]]


def wilder(s: pd.Series, period: int) -> pd.Series:
    return s.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()


def calculate_macd(df: pd.DataFrame, fast=12, slow=26, signal=9) -> pd.DataFrame:
    ema_fast = df["close"].ewm(span=fast, adjust=False, min_periods=fast).mean()
    ema_slow = df["close"].ewm(span=slow, adjust=False, min_periods=slow).mean()
    macd = ema_fast - ema_slow
    sig = macd.ewm(span=signal, adjust=False, min_periods=signal).mean()
    return pd.DataFrame({"macd": macd, "macd_signal": sig, "macd_hist": macd - sig},
                        index=df.index)


def calculate_dmi(df: pd.DataFrame, period: int = 14) -> pd.DataFrame:
    high, low, close = df["high"], df["low"], df["close"]
    prev_close = close.shift(1)
    tr = pd.concat([high - low,
                    (high - prev_close).abs(),
                    (low - prev_close).abs()], axis=1).max(axis=1)
    up, down = high.diff(), -low.diff()
    pos_dm = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=df.index)
    neg_dm = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=df.index)

    tr_s, pos_s, neg_s = wilder(tr, period), wilder(pos_dm, period), wilder(neg_dm, period)
    pos_di = 100 * pos_s / tr_s
    neg_di = 100 * neg_s / tr_s
    dx = 100 * (pos_di - neg_di).abs() / (pos_di + neg_di).replace(0, np.nan)
    return pd.DataFrame({"plus_di": pos_di, "minus_di": neg_di, "dx": dx,
                         "adx": wilder(dx, period)}, index=df.index)


def process_symbol(ticker_info: dict, tf: str) -> dict:
    cfg = TF_CONFIG[tf]
    symbol = ticker_info["symbol"]
    try:
        df = fetch_klines(symbol, cfg["interval"], cfg["limit"])
        if len(df) < cfg["min_bars"]:
            return {"symbol": symbol, "status": f"history {len(df)}<{cfg['min_bars']} bars"}

        macd_df, dmi_df = calculate_macd(df), calculate_dmi(df)
        if not np.isfinite([macd_df["macd"].iloc[-1], dmi_df["adx"].iloc[-1]]).all():
            return {"symbol": symbol, "status": "warm-up incomplete"}

        k = cfg["slope_bars"]
        close = df["close"].iloc[-1]
        macd = macd_df["macd"].iloc[-1]
        macd_pct = 100.0 * macd / close           # skala bebas harga
        sig, sig_prev = macd_df["macd_signal"].iloc[-1], macd_df["macd_signal"].iloc[-1 - k]
        adx, adx_prev = dmi_df["adx"].iloc[-1], dmi_df["adx"].iloc[-1 - k]

        sig_up = bool(sig > sig_prev)
        adx_up = bool(adx > adx_prev)
        macd_ok = abs(macd_pct) <= cfg["macd_pct"]
        adx_ok = True if cfg["adx_band"] is None else (
            cfg["adx_band"][0] <= adx <= cfg["adx_band"][1])

        return {
            "symbol": symbol, "tf": tf, "close": close,
            "vol_24h_m": ticker_info["quote_volume"] / 1e6,
            "macd_pct": macd_pct, "signal": sig, "sig_up": sig_up,
            "adx": adx, "adx_up": adx_up,
            "+di": dmi_df["plus_di"].iloc[-1], "-di": dmi_df["minus_di"].iloc[-1],
            "bars": len(df), "matched": sig_up and adx_up and macd_ok and adx_ok,
            "status": "OK",
        }
    except Exception as e:
        return {"symbol": symbol, "status": f"Error: {type(e).__name__}: {e}"}


def run_scan(tf: str, symbols: list[dict] | None = None) -> pd.DataFrame:
    cfg = TF_CONFIG[tf]
    started = time.time()
    now = server_now()
    print(f"\n{'='*104}")
    print(f" Binance {tf} scan | {now:%Y-%m-%d %H:%M:%S} UTC | "
          f"MACD%<= {cfg['macd_pct']} | ADX {cfg['adx_band']} | slope {cfg['slope_bars']} bar")
    print(f"{'='*104}")

    tickers = symbols if symbols is not None else get_top_volume_symbols()
    rows, errors = [], []
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(process_symbol, t, tf): t["symbol"] for t in tickers}
        for f in as_completed(futs):
            res = f.result()
            (rows if res.get("status") == "OK" else errors).append(res)

    if not rows:
        print("Tidak ada data.")
        if errors:
            print("Gagal:", ", ".join(f"{e['symbol']}={e['status']}" for e in errors))
        return pd.DataFrame()

    df = pd.DataFrame(rows).sort_values("vol_24h_m", ascending=False).reset_index(drop=True)
    cols = ["symbol", "close", "macd_pct", "signal", "sig_up", "adx", "adx_up", "+di", "-di"]
    matches = df[df["matched"]]
    print(f"\n[MATCH] {len(matches)} dari {len(df)} simbol (band + slope, candle closed):")
    print(matches[cols].to_string(index=False, float_format=lambda v: f"{v:,.4f}")
          if len(matches) else "  (kosong pada candle ini)")
    print(f"\n[SKIP] {len(errors)} simbol: {', '.join(e['symbol'] for e in errors) or '-'}")
    print(f"\n{len(df)} simbol dalam {time.time() - started:.1f}s")
    return df


# --- penjadwalan berbasis kalender UTC ----------------------------------------
def next_close(tf: str, now: datetime) -> datetime:
    """Waktu (UTC) candle berikutnya dibuka = close candle berjalan."""
    if tf == "6h":
        return now.replace(minute=0, second=0, microsecond=0) + timedelta(
            hours=(6 - now.hour % 6) % 6 or 6)
    if tf == "1d":
        d = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return d + timedelta(days=1)
    if tf == "1w":
        d = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=now.weekday())
        return d + timedelta(days=7)
    if tf == "1M":
        d = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
        return d.replace(year=y, month=m)
    raise ValueError(tf)


BUFFER_S = {"6h": 5, "1d": 15, "1w": 20, "1M": 20}


def start_scheduler(timeframes: list[str]) -> None:
    sync_clock()
    print(f"Server clock offset: {_server_offset_ms / 1000:+.2f}s")
    last_run: dict[str, datetime] = {}

    # scan pertama: jalan sekarang untuk TF yang candle terakhirnya sudah close
    for tf in timeframes:
        run_scan(tf)
        last_run[tf] = server_now()

    while True:
        now = server_now()
        tf = min(timeframes, key=lambda t: next_close(t, now))
        target = next_close(tf, now) + timedelta(seconds=BUFFER_S[tf])
        wait = (target - now).total_seconds()
        print(f"\n[Sleep] {tf} close pukul {target:%Y-%m-%d %H:%M:%S} UTC "
              f"({wait / 3600:.2f} jam lagi)")
        while wait > 0:
            time.sleep(min(wait, 300))          # bangun tiap 5 menit: tahan suspend/drift
            now = server_now()
            wait = (next_close(tf, now) + timedelta(seconds=BUFFER_S[tf]) - now).total_seconds()
            if wait > 0 and _server_offset_ms == 0.0:
                sync_clock()
        sync_clock()
        try:
            run_scan(tf)
            last_run[tf] = server_now()
        except requests.RequestException as err:
            print(f"Network error {tf}: {err}")


if __name__ == "__main__":
    import sys
    tfs = sys.argv[1:] or ["6h", "1d", "1w", "1M"]
    bad = [t for t in tfs if t not in TF_CONFIG]
    if bad:
        raise SystemExit(f"TF tidak dikenal: {bad}. Pilih dari {list(TF_CONFIG)}")
    sync_clock()
    run_scan(tfs[0])
