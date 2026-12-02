# -*- coding: utf-8 -*-
"""Pure-python technical indicators.

Odoo tidak membawa pandas/numpy, jadi MACD dan DMI dihitung di sini tanpa
dependensi eksternal. Semantiknya mengikuti versi pandas yang dipakai pada
prototipe (``ewm(adjust=False)`` untuk EMA, Wilder's RMA dengan seed SMA untuk
DMI/ADX), supaya angka dari ``binance_mtf.py`` tetap sebanding.

Semua fungsi menerima list of float dan mengembalikan list dengan panjang sama;
nilai yang belum matang adalah ``None``.
"""
from __future__ import annotations

from typing import List, Optional

Number = Optional[float]


def ema(values: List[float], span: int) -> List[float]:
    """Exponential moving average, ``ewm(span=span, adjust=False)``.

    Nilai pertama dipakai sebagai seed (sama dengan perilaku pandas).
    """
    if not values:
        return []
    alpha = 2.0 / (span + 1.0)
    out = [float(values[0])]
    for value in values[1:]:
        out.append(value * alpha + out[-1] * (1.0 - alpha))
    return out


def rma(values: List[float], period: int) -> List[Number]:
    """Wilder's smoothing (RMA) dengan seed SMA pada ``period`` nilai pertama."""
    out: List[Number] = [None] * len(values)
    if period <= 0 or len(values) < period:
        return out
    seed = sum(values[:period]) / float(period)
    out[period - 1] = seed
    for i in range(period, len(values)):
        prev = out[i - 1]
        out[i] = (prev * (period - 1) + values[i]) / float(period)
    return out


def macd(closes: List[float], fast: int = 12, slow: int = 26,
         signal: int = 9) -> dict:
    """MACD line, signal line, histogram.

    Returns ``{"macd": [...], "signal": [...], "hist": [...], "warmup": n}``
    where ``warmup`` adalah jumlah bar pertama yang belum bisa dipercaya
    (perkiraan konvensional: 3 x span EMA lambat).
    """
    if not closes:
        return {"macd": [], "signal": [], "hist": [], "warmup": slow * 3}
    ema_fast = ema(closes, fast)
    ema_slow = ema(closes, slow)
    macd_line = [f - s for f, s in zip(ema_fast, ema_slow)]
    signal_line = ema(macd_line, signal)
    hist = [m - s for m, s in zip(macd_line, signal_line)]
    return {
        "macd": macd_line,
        "signal": signal_line,
        "hist": hist,
        "warmup": slow * 3,
    }


def true_range(highs: List[float], lows: List[float],
               closes: List[float]) -> List[float]:
    out = []
    for i in range(len(highs)):
        if i == 0:
            out.append(highs[0] - lows[0])
        else:
            prev_close = closes[i - 1]
            out.append(max(highs[i] - lows[i],
                           abs(highs[i] - prev_close),
                           abs(lows[i] - prev_close)))
    return out


def directional_movement(highs: List[float],
                         lows: List[float]) -> tuple:
    pos_dm = [0.0]
    neg_dm = [0.0]
    for i in range(1, len(highs)):
        up_move = highs[i] - highs[i - 1]
        down_move = lows[i - 1] - lows[i]
        pos_dm.append(up_move if (up_move > down_move and up_move > 0) else 0.0)
        neg_dm.append(down_move if (down_move > up_move and down_move > 0) else 0.0)
    return pos_dm, neg_dm


def dmi(highs: List[float], lows: List[float], closes: List[float],
        period: int = 14) -> dict:
    """+DI, -DI, DX dan ADX (Wilder). Bar yang belum matang bernilai None."""
    n = len(closes)
    empty = {"plus_di": [None] * n, "minus_di": [None] * n,
             "dx": [None] * n, "adx": [None] * n, "warmup": period * 2}
    if n < period + 2:
        return empty

    tr_smooth = rma(true_range(highs, lows, closes), period)
    pos_dm, neg_dm = directional_movement(highs, lows)
    pos_smooth = rma(pos_dm, period)
    neg_smooth = rma(neg_dm, period)

    plus_di: List[Number] = [None] * n
    minus_di: List[Number] = [None] * n
    dx: List[Number] = [None] * n
    for i in range(n):
        tr = tr_smooth[i]
        if tr is None:
            continue
        if tr == 0:
            # rentang nol (pasar diam): tidak ada arah, DX dianggap 0
            dx[i] = 0.0
            continue
        p = 100.0 * pos_smooth[i] / tr
        m = 100.0 * neg_smooth[i] / tr
        plus_di[i] = p
        minus_di[i] = m
        total = p + m
        dx[i] = 100.0 * abs(p - m) / total if total else 0.0

    start = period - 1
    dx_seq = [dx[i] for i in range(start, n)]
    adx_seq = rma(dx_seq, period)
    adx: List[Number] = [None] * n
    for offset, value in enumerate(adx_seq):
        if value is not None:
            adx[start + offset] = value

    return {"plus_di": plus_di, "minus_di": minus_di, "dx": dx, "adx": adx,
            "warmup": period * 2}
