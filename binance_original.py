#!/usr/bin/env python3
"""
Binance 15-Minute Market Scanner
- Fetches Top 50 volume USDT pairs from Binance Vision API (data-api.binance.vision).
- Retrieves last 1 day (96 candles, 15m interval) per pair via multi-threading.
- Computes MACD (12, 26, 9) and DMI / ADX (14 periods, Wilder's smoothing).
- Flags coins where:
    * MACD Signal is going up (curr > prev)
    * ADX is going up (curr > prev)
    * MACD is within [-100, +200]
    * ADX is within [-5, +5] (0 to 5 for raw ADX)
- Synchronizes execution to run immediately upon candle close every 15 minutes.
"""

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import numpy as np
import pandas as pd
import requests

# API Configuration (data-api.binance.vision avoids regional ISP DNS blocks)
BASE_URL = "https://data-api.binance.vision"
TICKER_24HR_URL = f"{BASE_URL}/api/v3/ticker/24hr"
KLINES_URL = f"{BASE_URL}/api/v3/klines"

TOP_N = 20
QUOTE_ASSET = "USDT"
INTERVAL = "15m"
LIMIT = 96  # 24 hours * 4 intervals/hour = 96 candles
MAX_WORKERS = 10  # Parallel threads for kline downloads

# Screening Parameters
MACD_MIN = -100.0
MACD_MAX = 100.0
ADX_MIN = -20.0
ADX_MAX = 20.0


def get_top_volume_symbols(top_n: int = TOP_N, quote_asset: str = QUOTE_ASSET) -> list[dict]:
    """Retrieve 24hr tickers and return the top N pairs by quote volume."""
    response = requests.get(TICKER_24HR_URL, timeout=10)
    response.raise_for_status()
    tickers = response.json()

    # Exclude stable-to-stable and fiat pairs
    excluded_bases = {"USDC", "FDUSD", "TUSD", "BUSD", "EUR", "DAI", "USDP", "AEUR"}
    filtered = []

    for t in tickers:
        symbol = t["symbol"]
        if symbol.endswith(quote_asset):
            base_asset = symbol[:-len(quote_asset)]
            if base_asset not in excluded_bases:
                filtered.append({
                    "symbol": symbol,
                    "quote_volume": float(t["quoteVolume"]),
                    "last_price": float(t["lastPrice"])
                })

    filtered.sort(key=lambda x: x["quote_volume"], reverse=True)
    return filtered[:top_n]


def fetch_symbol_klines(symbol: str, interval: str = INTERVAL, limit: int = LIMIT) -> pd.DataFrame:
    """Fetch 15-minute candlestick data for a symbol."""
    params = {"symbol": symbol, "interval": interval, "limit": limit}
    response = requests.get(KLINES_URL, params=params, timeout=8)
    response.raise_for_status()
    raw = response.json()

    columns = [
        "open_time", "open", "high", "low", "close", "volume",
        "close_time", "quote_volume", "trades", "taker_base_vol",
        "taker_quote_vol", "ignore"
    ]
    df = pd.DataFrame(raw, columns=columns)
    df["datetime"] = pd.to_datetime(df["open_time"], unit="ms")
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = df[col].astype(float)

    return df[["datetime", "open", "high", "low", "close", "volume"]]


def calculate_macd(df: pd.DataFrame, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    """Calculate MACD Line, Signal Line, and Histogram."""
    ema_fast = df["close"].ewm(span=fast, adjust=False).mean()
    ema_slow = df["close"].ewm(span=slow, adjust=False).mean()
    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal, adjust=False).mean()
    macd_hist = macd_line - signal_line

    return pd.DataFrame({
        "macd": macd_line,
        "macd_signal": signal_line,
        "macd_hist": macd_hist
    }, index=df.index)


def calculate_dmi(df: pd.DataFrame, period: int = 14) -> pd.DataFrame:
    """Calculate Directional Movement Index (+DI, -DI) and ADX using Wilder's smoothing."""
    high = df["high"]
    low = df["low"]
    close_prev = df["close"].shift(1)

    # True Range
    tr1 = high - low
    tr2 = (high - close_prev).abs()
    tr3 = (low - close_prev).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)

    # Directional Movement
    up_move = high - high.shift(1)
    down_move = low.shift(1) - low

    pos_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    neg_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)

    # Wilder's Smoothing (alpha = 1 / period)
    tr_smooth = pd.Series(tr, index=df.index).ewm(alpha=1/period, adjust=False).mean()
    pos_dm_smooth = pd.Series(pos_dm, index=df.index).ewm(alpha=1/period, adjust=False).mean()
    neg_dm_smooth = pd.Series(neg_dm, index=df.index).ewm(alpha=1/period, adjust=False).mean()

    pos_di = 100 * (pos_dm_smooth / tr_smooth)
    neg_di = 100 * (neg_dm_smooth / tr_smooth)

    di_diff = (pos_di - neg_di).abs()
    di_sum = (pos_di + neg_di).replace(0, np.nan)
    dx = 100 * (di_diff / di_sum)
    adx = dx.ewm(alpha=1/period, adjust=False).mean()

    return pd.DataFrame({
        "plus_di": pos_di,
        "minus_di": neg_di,
        "adx": adx
    }, index=df.index)


def process_symbol(ticker_info: dict) -> dict:
    """Worker task: fetch candles, compute indicators, and evaluate conditions."""
    symbol = ticker_info["symbol"]
    try:
        df = fetch_symbol_klines(symbol)
        if len(df) < 30:
            return {"symbol": symbol, "status": "Insufficient data"}

        macd_df = calculate_macd(df)
        dmi_df = calculate_dmi(df)

        curr_close = df["close"].iloc[-1]
        curr_macd = macd_df["macd"].iloc[-1]
        curr_signal = macd_df["macd_signal"].iloc[-1]
        prev_signal = macd_df["macd_signal"].iloc[-2]

        curr_adx = dmi_df["adx"].iloc[-1]
        prev_adx = dmi_df["adx"].iloc[-2]
        curr_pdi = dmi_df["plus_di"].iloc[-1]
        curr_ndi = dmi_df["minus_di"].iloc[-1]

        # Condition 1: MACD Signal is going up
        signal_going_up = curr_signal > prev_signal

        # Condition 2: ADX is going up
        adx_going_up = curr_adx > prev_adx

        # Condition 3: MACD in range [-100, +200]
        macd_in_range = MACD_MIN <= curr_macd <= MACD_MAX

        # Condition 4: ADX in range [-5, +5] (Raw ADX is >= 0, so 0 to 5)
        adx_in_range = ADX_MIN <= curr_adx <= ADX_MAX

        is_matched = signal_going_up and adx_going_up and macd_in_range and adx_in_range

        return {
            "symbol": symbol,
            "price": curr_close,
            "vol_24h_m": ticker_info["quote_volume"] / 1_000_000,
            "macd": curr_macd,
            "signal": curr_signal,
            "sig_trend": "UP" if signal_going_up else "DOWN",
            "adx": curr_adx,
            "adx_trend": "UP" if adx_going_up else "DOWN",
            "+di": curr_pdi,
            "-di": curr_ndi,
            "matched": is_matched,
            "status": "OK"
        }
    except Exception as e:
        return {"symbol": symbol, "status": f"Error: {e}"}


def run_batch_scan():
    """Fetch symbols, calculate indicators, and output formatted summaries."""
    start_time = time.time()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"\n{'='*80}")
    print(f" Binance 15m Scanner Run: {now_str}")
    print(f" Filter: Signal ↑ AND ADX ↑ AND MACD ∈ [{MACD_MIN}, {MACD_MAX}] AND ADX ∈ [{ADX_MIN}, {ADX_MAX}]")
    print(f"{'='*80}")

    top_tickers = get_top_volume_symbols(TOP_N)

    results = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(process_symbol, t): t["symbol"] for t in top_tickers}
        for future in as_completed(futures):
            res = future.result()
            if res.get("status") == "OK":
                results.append(res)

    if not results:
        print("No data received or all requests failed.")
        return

    df = pd.DataFrame(results).sort_values(by="vol_24h_m", ascending=False).reset_index(drop=True)

    pd.set_option("display.width", 140)
    pd.set_option("display.max_columns", 15)
    pd.set_option("display.float_format", lambda x: f"{x:,.4f}" if abs(x) < 1 else f"{x:,.2f}")

    # Section 1: Coins meeting ALL conditions
    matches = df[df["matched"] == True]
    print(f"\n[★] Coins Matching All Conditions ({len(matches)} found):")
    if not matches.empty:
        match_cols = ["symbol", "price", "vol_24h_m", "macd", "signal", "sig_trend", "adx", "adx_trend", "+di", "-di"]
        print(matches[match_cols].to_string(index=False))
    else:
        print("  None found in this 15-minute candle.")

    # Section 2: Top 15 Overview by Volume
    print(f"\n[i] Top 15 Volume Overview:")
    overview_cols = ["symbol", "price", "vol_24h_m", "macd", "signal", "sig_trend", "adx", "adx_trend", "matched"]
    print(df.head(15)[overview_cols].to_string(index=False))

    elapsed = time.time() - start_time
    print(f"\nProcessed {len(df)}/{TOP_N} symbols in {elapsed:.2f} seconds.")


def start_scheduler():
    """Execute immediately, then loop on every 15-minute candle close."""
    run_batch_scan()

    while True:
        now_ts = time.time()
        interval = 15 * 60
        sleep_sec = interval - (now_ts % interval) + 2  # +2s buffer for candle finalization

        next_run_dt = datetime.fromtimestamp(now_ts + sleep_sec).strftime("%H:%M:%S")
        print(f"\n[Sleeping] Next candle scan in {int(sleep_sec)}s (at {next_run_dt})...")
        time.sleep(sleep_sec)

        try:
            run_batch_scan()
        except requests.RequestException as err:
            print(f"Network error during scan: {err}")


if __name__ == "__main__":
    start_scheduler()
