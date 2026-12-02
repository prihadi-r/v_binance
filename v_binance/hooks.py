# -*- coding: utf-8 -*-
"""Hook pemasangan: susun dashboard setelah semua record aksi tersedia."""
import logging

_logger = logging.getLogger(__name__)


def post_init_hook(env):
    try:
        env["v_binance.dashboard"].rebuild()
    except Exception:  # noqa: BLE001 - dashboard gagal tidak boleh membatalkan instalasi
        _logger.exception("v_binance: gagal menyusun dashboard")
