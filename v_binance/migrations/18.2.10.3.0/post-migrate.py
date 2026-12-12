# -*- coding: utf-8 -*-
"""Aktifkan aturan sinyal kuat 1D + 4H pada instalasi yang sudah ada.

Sebelum versi ini parameter ``v_binance.strong_mode`` bernilai ``entry``
(aturan lama 6H/1D/1W). Nilai itu diganti ke ``1d4h`` supaya dashboard langsung
memakai aturan baru; pilihan ``trend``/``loose`` yang disengaja tidak diubah.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    params = env["ir.config_parameter"].sudo()
    mode = params.get_param("v_binance.strong_mode")
    if mode in (None, False, "", "entry"):
        params.set_param("v_binance.strong_mode", "1d4h")
        _logger.info("v_binance: mode sinyal kuat diubah ke 1d4h")
