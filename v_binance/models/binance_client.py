# -*- coding: utf-8 -*-
"""Klien HTTP tipis untuk Binance public market data.

Endpoint ``data-api.binance.vision`` dipakai karena hanya menyajikan data pasar
tanpa perlu API key, dan tidak terkena blokir DNS ISP tertentu seperti
``api.binance.com``. Semua akses bersifat read-only.
"""
from __future__ import annotations

import threading

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

DEFAULT_BASE_URL = "https://data-api.binance.vision"
DEFAULT_FUTURES_URL = "https://fapi.binance.com"

# kolom /api/v3/klines
KLINE_FIELDS = (
    "open_time", "open", "high", "low", "close", "volume",
    "close_time", "quote_volume", "trades", "taker_base", "taker_quote", "ignore",
)


class BinanceError(Exception):
    """Kegagalan dari sisi Binance (HTTP, jaringan, atau payload tidak valid)."""


class BinanceClient:
    """Thread-safe: satu ``requests.Session`` per thread."""

    def __init__(self, base_url: str = DEFAULT_BASE_URL, timeout: int = 20,
                 retries: int = 3):
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = timeout
        self.retries = retries
        self._local = threading.local()

    # ------------------------------------------------------------------ http
    @property
    def session(self) -> requests.Session:
        session = getattr(self._local, "session", None)
        if session is None:
            session = requests.Session()
            retry = Retry(
                total=self.retries,
                connect=self.retries,
                read=self.retries,
                backoff_factor=0.5,
                status_forcelist=(429, 418, 500, 502, 503, 504),
                allowed_methods=frozenset({"GET"}),
                respect_retry_after_header=True,
            )
            adapter = HTTPAdapter(max_retries=retry, pool_maxsize=16)
            session.mount("https://", adapter)
            session.headers.update({"User-Agent": "v_binance-odoo/1.0"})
            self._local.session = session
        return session

    def _get(self, path: str, params: dict | None = None):
        url = f"{self.base_url}{path}"
        try:
            response = self.session.get(url, params=params, timeout=self.timeout)
        except requests.RequestException as exc:
            raise BinanceError(f"{path}: {exc}") from exc
        if response.status_code == 451:
            raise BinanceError(f"{path}: diblokir secara geografis (HTTP 451)")
        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            raise BinanceError(f"{path}: HTTP {response.status_code}") from exc
        try:
            return response.json()
        except ValueError as exc:
            raise BinanceError(f"{path}: respons bukan JSON") from exc

    # ------------------------------------------------------------- endpoints
    def server_time_ms(self) -> int:
        """Jam server Binance dalam milidetik (dipakai untuk deteksi candle closed)."""
        payload = self._get("/api/v3/time")
        try:
            return int(payload["serverTime"])
        except (KeyError, TypeError, ValueError) as exc:
            raise BinanceError("/api/v3/time: serverTime tidak ada") from exc

    def tickers_24h(self) -> list:
        payload = self._get("/api/v3/ticker/24hr")
        if not isinstance(payload, list):
            raise BinanceError("/api/v3/ticker/24hr: payload tidak valid")
        return payload

    def klines(self, symbol: str, interval: str, limit: int = 1000) -> list:
        payload = self._get("/api/v3/klines",
                            {"symbol": symbol, "interval": interval,
                             "limit": limit})
        if not isinstance(payload, list):
            raise BinanceError(f"klines({symbol}): payload tidak valid")
        return payload


def parse_kline(raw) -> dict:
    """Ubah satu baris JSON klines menjadi dict bertipe."""
    if not isinstance(raw, (list, tuple)) or len(raw) < 7:
        raise BinanceError("baris kline tidak lengkap")
    return {
        "open_time": int(raw[0]),
        "open": float(raw[1]),
        "high": float(raw[2]),
        "low": float(raw[3]),
        "close": float(raw[4]),
        "volume": float(raw[5]),
        "close_time": int(raw[6]),
        "quote_volume": float(raw[7]) if raw[7] is not None else 0.0,
    }


class FuturesClient(BinanceClient):
    """Klien USDⓈ-M futures (perpetual), endpoint ``/fapi/v1``.

    Format kline sama dengan spot untuk 7 kolom pertama, sehingga
    :func:`parse_kline` bisa dipakai apa adanya.
    """

    def __init__(self, base_url: str = DEFAULT_FUTURES_URL, timeout: int = 20,
                 retries: int = 3):
        super().__init__(base_url=base_url, timeout=timeout, retries=retries)

    def server_time_ms(self) -> int:
        payload = self._get("/fapi/v1/time")
        try:
            return int(payload["serverTime"])
        except (KeyError, TypeError, ValueError) as exc:
            raise BinanceError("/fapi/v1/time: serverTime tidak ada") from exc

    def tickers_24h(self) -> list:
        payload = self._get("/fapi/v1/ticker/24hr")
        if not isinstance(payload, list):
            raise BinanceError("/fapi/v1/ticker/24hr: payload tidak valid")
        return payload

    def klines(self, symbol: str, interval: str, limit: int = 1000) -> list:
        payload = self._get("/fapi/v1/klines",
                            {"symbol": symbol, "interval": interval,
                             "limit": limit})
        if not isinstance(payload, list):
            raise BinanceError(f"futures klines({symbol}): payload tidak valid")
        return payload

    def perpetual_symbols(self) -> set:
        """Simbol kontrak PERPETUAL yang sedang TRADING."""
        payload = self._get("/fapi/v1/exchangeInfo")
        symbols = payload.get("symbols") if isinstance(payload, dict) else None
        if not symbols:
            raise BinanceError("/fapi/v1/exchangeInfo: payload tidak valid")
        return {
            item["symbol"] for item in symbols
            if item.get("contractType") == "PERPETUAL"
            and item.get("status") == "TRADING"
            and item.get("quoteAsset") == "USDT"
        }
