# -*- coding: utf-8 -*-
"""Halaman pengaturan Binance mandiri (Konfigurasi ▸ Pengaturan Binance).

Sebelumnya halaman ini memakai ``res.config.settings``. Di Odoo 18.2 action
standalone ke model itu memicu error di form Settings, jadi halaman ini dibuat
sebagai TransientModel biasa: form-nya dirender seperti form Odoo umum dan
nilainya tetap disimpan di ``ir.config_parameter`` yang sama.
"""
from odoo import api, fields, models

PARAMS = {
    "v_binance_strong_mode": ("v_binance.strong_mode", "1d4h", str),
    "v_binance_strong_universe": ("v_binance.strong_universe", 200, int),
    "v_binance_strong_min_turnover": ("v_binance.strong_min_turnover", 1_000_000.0, float),
    "v_binance_strong_top": ("v_binance.strong_top", 5, int),
    "v_binance_trend_min_turnover": ("v_binance.trend_min_turnover", 1_000_000.0, float),
    "v_binance_base_url": ("v_binance.base_url", "https://data-api.binance.vision", str),
    "v_binance_telegram_enabled": ("v_binance.telegram_enabled", False, bool),
    "v_binance_telegram_token": ("v_binance.telegram_token", "", str),
    "v_binance_telegram_chat_id": ("v_binance.telegram_chat_id", "", str),
    "v_binance_telegram_api": ("v_binance.telegram_api", "https://api.telegram.org", str),
    "v_binance_timeout": ("v_binance.timeout", 20, int),
}

STRONG_MODES = ("1d4h", "entry", "trend", "loose")


class VBinanceSettings(models.TransientModel):
    _name = "v_binance.settings"
    _description = "Pengaturan Binance"

    v_binance_strong_mode = fields.Selection(
        [("1d4h", "1D + 4H — 3 candle harian searah & konfirmasi 4H"),
         ("entry", "Entry (lama) — 1D penuh + 6H/1W searah"),
         ("trend", "Trend (lama) — ADX naik + histogram searah di 3 TF"),
         ("loose", "Loose (lama) — DI searah 3 TF + ADX 1D >= 20 + MACD sisi")],
        string="Mode Sinyal Kuat", default="1d4h", required=True,
        help="Bawaan: sinyal kuat 1D — tiga candle harian searah dan 4H "
             "mengonfirmasi arah. Mode lama memakai konfluensi 6H/1D/1W.")
    v_binance_strong_universe = fields.Integer(
        string="Jumlah Koin Dipindai", default=200,
        help="Berapa koin (diurut turnover 24 jam) yang diperiksa untuk sinyal kuat.")
    v_binance_strong_min_turnover = fields.Float(
        string="Turnover Minimum (USD)", default=1_000_000.0)
    v_binance_strong_top = fields.Integer(
        string="Jumlah per Arah", default=5)
    v_binance_trend_min_turnover = fields.Float(
        string="Turnover Minimum Tren 7 Hari (USD)", default=1_000_000.0)
    v_binance_base_url = fields.Char(
        string="Binance Base URL", default="https://data-api.binance.vision")
    v_binance_telegram_enabled = fields.Boolean(
        string="Kirim Sinyal 15M ke Telegram", default=False)
    v_binance_telegram_token = fields.Char(
        string="Bot Token",
        help="Token bot Telegram (mis. milik Hermes di server ini).")
    v_binance_telegram_chat_id = fields.Char(string="Chat ID")
    v_binance_telegram_api = fields.Char(
        string="Telegram API", default="https://api.telegram.org")
    v_binance_timeout = fields.Integer(
        string="Timeout HTTP (detik)", default=20)

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        params = self.env["ir.config_parameter"].sudo()
        for field, (key, default, cast) in PARAMS.items():
            if field not in fields_list:
                continue
            raw = params.get_param(key, default)
            if cast is bool:
                res[field] = str(raw).strip().lower() in ("1", "true", "yes", "on")
            else:
                try:
                    res[field] = cast(raw)
                except (TypeError, ValueError):
                    res[field] = default
        if res.get("v_binance_strong_mode") not in STRONG_MODES:
            res["v_binance_strong_mode"] = "1d4h"
        return res

    def action_save(self):
        self.ensure_one()
        params = self.env["ir.config_parameter"].sudo()
        params.set_param("v_binance.strong_mode", self.v_binance_strong_mode or "1d4h")
        params.set_param("v_binance.strong_universe", self.v_binance_strong_universe or 200)
        params.set_param("v_binance.strong_min_turnover",
                         self.v_binance_strong_min_turnover or 0.0)
        params.set_param("v_binance.strong_top", self.v_binance_strong_top or 5)
        params.set_param("v_binance.trend_min_turnover",
                         self.v_binance_trend_min_turnover or 0.0)
        params.set_param("v_binance.base_url", self.v_binance_base_url or "")
        params.set_param("v_binance.telegram_enabled",
                         "1" if self.v_binance_telegram_enabled else "0")
        params.set_param("v_binance.telegram_token", self.v_binance_telegram_token or "")
        params.set_param("v_binance.telegram_chat_id", self.v_binance_telegram_chat_id or "")
        params.set_param("v_binance.telegram_api",
                         self.v_binance_telegram_api or "https://api.telegram.org")
        params.set_param("v_binance.timeout", self.v_binance_timeout or 20)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": "Pengaturan Binance",
                "message": "Pengaturan disimpan.",
                "type": "success",
                "sticky": False,
                "next": {"type": "ir.actions.act_window_close"},
            },
        }

    def action_test_telegram(self):
        self.ensure_one()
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
        self.ensure_one()
        self.action_save()
        self.env["v_binance.strong"]._run_snapshot()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"title": "Sinyal Kuat",
                       "message": "Snapshot diperbarui.",
                       "type": "success", "sticky": False},
        }
