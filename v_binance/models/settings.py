# -*- coding: utf-8 -*-
"""Halaman pengaturan Binance di dalam Odoo (Settings ▸ Binance)."""
from odoo import api, fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    v_binance_strong_mode = fields.Selection(
        [("1d4h", "1D + 4H — 3 candle harian searah & konfirmasi 4H"),
         ("entry", "Entry (lama) — 1D penuh + 6H/1W searah"),
         ("trend", "Trend (lama) — ADX naik + histogram searah di 3 TF"),
         ("loose", "Loose (lama) — DI searah 3 TF + ADX 1D >= 20 + MACD sisi")],
        string="Mode Sinyal Kuat", default="1d4h",
        config_parameter="v_binance.strong_mode",
        help="Bawaan: sinyal kuat 1D — tiga candle harian searah dan 4H "
             "mengonfirmasi arah. Mode lama memakai konfluensi 6H/1D/1W.")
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
    v_binance_telegram_enabled = fields.Boolean(
        string="Kirim Sinyal 15M ke Telegram", default=False,
        config_parameter="v_binance.telegram_enabled")
    v_binance_telegram_token = fields.Char(
        string="Bot Token", config_parameter="v_binance.telegram_token",
        help="Token bot Telegram (mis. milik Hermes di server ini).")
    v_binance_telegram_chat_id = fields.Char(
        string="Chat ID", config_parameter="v_binance.telegram_chat_id")
    v_binance_telegram_api = fields.Char(
        string="Telegram API", default="https://api.telegram.org",
        config_parameter="v_binance.telegram_api")
    v_binance_timeout = fields.Integer(
        string="Timeout HTTP (detik)", default=20,
        config_parameter="v_binance.timeout")

    def action_test_telegram(self):
        result = self.env["v_binance.telegram"].action_send_test()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"title": "Telegram",
                       "message": "Terkirim." if result.get("sent")
                                  else "Gagal: %s" % result.get("reason"),
                       "type": "success" if result.get("sent") else "danger",
                       "sticky": False},
        }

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
