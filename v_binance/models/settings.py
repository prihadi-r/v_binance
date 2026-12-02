# -*- coding: utf-8 -*-
"""Halaman pengaturan Binance di dalam Odoo (Settings ▸ Binance)."""
from odoo import api, fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    v_binance_strong_mode = fields.Selection(
        [("entry", "Entry — aturan persis (ADX tembus 20 + MACD tembus 0)"),
         ("trend", "Trend — ADX naik + histogram searah di 3 TF"),
         ("loose", "Loose — DI searah 3 TF + ADX 1D >= 20 + MACD di sisi arah")],
        string="Mode Sinyal Kuat", default="entry",
        config_parameter="v_binance.strong_mode",
        help="Menentukan seberapa ketat kandidat dashboard Sinyal Kuat disaring.")
    v_binance_strong_universe = fields.Integer(
        string="Jumlah Koin Dipindai", default=200,
        config_parameter="v_binance.strong_universe",
        help="Berapa koin (diurut turnover 24 jam) yang diperiksa untuk sinyal kuat.")
    v_binance_strong_min_turnover = fields.Float(
        string="Turnover Minimum (USD)", default=1_000_000.0,
        config_parameter="v_binance.strong_min_turnover")
    v_binance_strong_top = fields.Integer(
        string="Jumlah per Arah", default=5,
        config_parameter="v_binance.strong_top")
    v_binance_trend_min_turnover = fields.Float(
        string="Turnover Minimum Tren 7 Hari (USD)", default=1_000_000.0,
        config_parameter="v_binance.trend_min_turnover")
    v_binance_base_url = fields.Char(
        string="Binance Base URL", default="https://data-api.binance.vision",
        config_parameter="v_binance.base_url")
    v_binance_timeout = fields.Integer(
        string="Timeout HTTP (detik)", default=20,
        config_parameter="v_binance.timeout")

    def action_refresh_strong(self):
        """Hitung ulang sinyal kuat dengan pengaturan yang tersimpan."""
        self.env["v_binance.strong"]._run_snapshot()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"title": "Sinyal Kuat",
                       "message": "Snapshot diperbarui.",
                       "type": "success", "sticky": False},
        }
