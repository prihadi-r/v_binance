# -*- coding: utf-8 -*-
"""Notifikasi Telegram untuk sinyal baru.

Memakai bot yang sama dengan Hermes di server ini: token dan chat id diambil
dari parameter Odoo (bukan ditanam di kode), sehingga bisa diganti kapan saja
dari Settings tanpa mengubah modul.
"""
import logging

import requests

from odoo import api, models

_logger = logging.getLogger(__name__)

DEFAULT_API = "https://api.telegram.org"


class VBinanceTelegram(models.AbstractModel):
    _name = "v_binance.telegram"
    _description = "Notifikasi Telegram Binance"

    @api.model
    def _config(self):
        params = self.env["ir.config_parameter"].sudo()
        return {
            "enabled": (params.get_param("v_binance.telegram_enabled", "0") or "0") == "1",
            "token": params.get_param("v_binance.telegram_token", "") or "",
            "chat_id": params.get_param("v_binance.telegram_chat_id", "") or "",
            "api": params.get_param("v_binance.telegram_api", DEFAULT_API) or DEFAULT_API,
        }

    @api.model
    def send(self, text):
        """Kirim pesan teks (HTML) ke chat yang dikonfigurasi."""
        cfg = self._config()
        if not cfg["enabled"]:
            return {"sent": False, "reason": "nonaktif"}
        if not cfg["token"] or not cfg["chat_id"]:
            return {"sent": False, "reason": "token/chat id belum diisi"}
        url = "%s/bot%s/sendMessage" % (cfg["api"].rstrip("/"), cfg["token"])
        try:
            response = requests.post(url, timeout=20, json={
                "chat_id": cfg["chat_id"],
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            })
        except requests.RequestException as exc:
            _logger.warning("v_binance telegram: gagal kirim (%s)", exc)
            return {"sent": False, "reason": str(exc)[:200]}
        if response.status_code >= 300:
            _logger.warning("v_binance telegram: HTTP %s %s",
                            response.status_code, response.text[:200])
            return {"sent": False, "reason": "HTTP %s" % response.status_code}
        return {"sent": True}

    @api.model
    def notify_new_entries(self, direction, rows, candle_time):
        """Kirim ringkasan sinyal baru untuk satu arah."""
        if not rows:
            return {"sent": False, "reason": "tidak ada sinyal baru"}
        title = "BULLISH" if direction == "up" else "BEARISH"
        icon = "\U0001F7E2" if direction == "up" else "\U0001F534"
        lines = ["%s <b>%s 15M</b> — %d sinyal baru" % (icon, title, len(rows))]
        for row in rows:
            lines.append("• <b>%s</b>%s · ADX %.2f · hist %+.6f" % (
                row["symbol"], " (PERP)" if row.get("is_perpetual") else "",
                row["adx"] or 0.0, row["hist"] or 0.0))
        if candle_time:
            lines.append("\U0001F551 Candle %s UTC" % candle_time.strftime("%d/%m %H:%M"))
        return self.send("\n".join(lines))

    @api.model
    def action_send_test(self):
        return self.send("\u2705 <b>v_binance</b> — notifikasi Telegram aktif.")
