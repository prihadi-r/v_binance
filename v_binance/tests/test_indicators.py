# -*- coding: utf-8 -*-
"""Uji indikator: sifat matematis + nilai karakterisasi (regresi)."""
import math

from odoo.tests import TransactionCase, tagged

from ..models import indicators


def _series():
    """Seri deterministik untuk nilai regresi (dibentuk dari formula, bukan acak)."""
    closes = [round(100 + 10 * math.sin(i / 5.0) + 0.3 * i, 4) for i in range(80)]
    highs = [round(c + 1.0 + (i % 3) * 0.1, 4) for i, c in enumerate(closes)]
    lows = [round(c - 1.0 - (i % 2) * 0.15, 4) for i, c in enumerate(closes)]
    return closes, highs, lows


@tagged("post_install", "-at_install")
class TestIndicators(TransactionCase):
    def test_ema_matches_manual_recursion(self):
        values = [10.0, 12.0, 11.0, 15.0]
        alpha = 2.0 / (3 + 1)
        expected = [10.0, 10.0 + alpha * (12.0 - 10.0)]
        expected.append(expected[-1] + alpha * (11.0 - expected[-1]))
        expected.append(expected[-1] + alpha * (15.0 - expected[-1]))
        for got, want in zip(indicators.ema(values, 3), expected):
            self.assertAlmostEqual(got, want, places=10)

    def test_ema_and_rma_of_constant_series(self):
        values = [50.0] * 40
        self.assertAlmostEqual(indicators.ema(values, 12)[-1], 50.0, places=10)
        self.assertAlmostEqual(indicators.rma(values, 14)[-1], 50.0, places=10)

    def test_rma_uses_sma_seed(self):
        values = [float(i) for i in range(1, 31)]
        smoothed = indicators.rma(values, 3)
        self.assertIsNone(smoothed[1])
        self.assertAlmostEqual(smoothed[2], 2.0, places=10)  # mean(1, 2, 3)
        self.assertAlmostEqual(smoothed[3], (2.0 * 2 + 4) / 3.0, places=10)

    def test_macd_characterisation(self):
        closes, _, _ = _series()
        result = indicators.macd(closes)
        self.assertAlmostEqual(result["macd"][-1], 3.0984630919, places=6)
        self.assertAlmostEqual(result["signal"][-1], 4.0411770357, places=6)
        self.assertAlmostEqual(result["hist"][-1], -0.9427139437, places=6)

    def test_dmi_characterisation(self):
        closes, highs, lows = _series()
        result = indicators.dmi(highs, lows, closes)
        self.assertAlmostEqual(result["adx"][-1], 39.0704633425, places=6)
        self.assertAlmostEqual(result["plus_di"][-1], 25.2446053353, places=6)
        self.assertAlmostEqual(result["minus_di"][-1], 25.2489642115, places=6)
        self.assertAlmostEqual(result["adx"][-5], 47.0345932891, places=6)

    def test_dmi_direction_properties(self):
        closes = [float(100 + i) for i in range(60)]
        result = indicators.dmi(closes, [c - 1 for c in closes], closes)
        self.assertGreater(result["plus_di"][-1], 99.0)
        self.assertAlmostEqual(result["minus_di"][-1], 0.0, places=6)
        self.assertAlmostEqual(result["adx"][-1], 100.0, places=6)

        falling = [float(200 - i) for i in range(60)]
        result = indicators.dmi(falling, falling, falling)  # high == low == close
        self.assertAlmostEqual(result["plus_di"][-1], 0.0, places=6)

    def test_dmi_flat_market_has_no_directional_strength(self):
        closes = [42.0] * 40
        result = indicators.dmi(closes, closes, closes)
        self.assertAlmostEqual(result["adx"][-1], 0.0, places=6)
        self.assertIsNone(result["plus_di"][-1])
