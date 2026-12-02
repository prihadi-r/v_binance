# -*- coding: utf-8 -*-
"""Bersihkan record DMI/ADX yang digantikan widget Tren 7 Hari."""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

# urut: menu -> action -> view (menghindari pelanggaran foreign key)
OBSOLETE = [
    "menu_v_binance_dmi_plus",
    "menu_v_binance_dmi_minus",
    "action_v_binance_top5_dmi",
    "action_v_binance_top5_dmi_minus",
    "action_v_binance_dash_dmi_plus",
    "action_v_binance_dash_dmi_minus",
    "action_v_binance_dash_adx",
    "action_v_binance_dash_timeframes",
    "action_v_binance_dash_pivot",
    "action_v_binance_dash_values",
    "view_v_binance_line_graph_top_dmi",
    "view_v_binance_line_graph_top_adx",
]


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    for name in OBSOLETE:
        record = env.ref("v_binance.%s" % name, raise_if_not_found=False)
        if not record:
            continue
        try:
            record.unlink()
            _logger.info("v_binance: record usang %s dihapus", name)
        except Exception:  # noqa: BLE001
            _logger.warning("v_binance: gagal menghapus %s", name, exc_info=True)
