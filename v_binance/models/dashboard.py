# -*- coding: utf-8 -*-
"""Penyusun dashboard: mengisi ``board.board`` dengan aksi grafik.

``board.board`` menerima id aksi **numerik** pada atribut ``name``, sedangkan id
itu baru diketahui setelah record aksi dimuat. Karena itu view dashboard dibuat
di XML (agar menu dan action bisa merujuk), lalu arch-nya ditulis ulang di sini
dengan id hasil ``env.ref``. Metode ini dipanggil dua kali:

* ``post_init_hook`` saat modul pertama kali dipasang;
* ``<function model="v_binance.dashboard" name="rebuild"/>`` di data XML,
  sehingga setiap upgrade menyusun ulang dashboard dengan id terbaru.
"""
import logging

from xml.sax.saxutils import escape

from odoo import api, models

_logger = logging.getLogger(__name__)

_MATCHED_DOMAIN = "[('matched', '=', True)]"
_TOP5_DAILY = "[('rank', '<=', 5), ('timeframe_code', '=', '1D')]"
_CTX_PLUS = "{'graph_measure': 'plus_di'}"
_CTX_MINUS = "{'graph_measure': 'minus_di'}"

# domain wajib ditulis pada atribut <action>: board.BoardAction hanya membaca
# atribut itu, bukan domain milik record act_window.
DASHBOARD_LAYOUT = [
    ("action_v_binance_dash_signals", "graph", "Sinyal per Simbol", _MATCHED_DOMAIN, None),
    ("action_v_binance_dash_macd", "graph", "MACD % Top 5 (1D)", _TOP5_DAILY, None),
    ("action_v_binance_dash_dmi_plus", "graph", "DMI +DI Top 5 (1D)", _TOP5_DAILY, _CTX_PLUS),
    ("action_v_binance_dash_dmi_minus", "graph", "DMI -DI Top 5 (1D)", _TOP5_DAILY, _CTX_MINUS),
    ("action_v_binance_dash_values", "pivot", "Nilai MACD % per Simbol", _TOP5_DAILY, None),
    ("action_v_binance_dash_runs", "list", "Scan Terakhir", None, None),
]


class VBinanceDashboard(models.AbstractModel):
    _name = "v_binance.dashboard"
    _description = "Binance Dashboard Builder"

    @api.model
    def rebuild(self):
        try:
            view = self.env.ref("v_binance.view_v_binance_board_form")
        except ValueError:  # pragma: no cover - view selalu ada di data
            _logger.warning("v_binance: view dashboard tidak ditemukan")
            return False

        columns = {0: [], 1: []}
        found = 0
        for xmlid, view_mode, label, domain, context in DASHBOARD_LAYOUT:
            try:
                action = self.env.ref("v_binance.%s" % xmlid)
            except ValueError:
                continue
            domain_attr = (' domain="%s"' % escape(domain)) if domain else ""
            context_attr = (' context="%s"' % escape(context)) if context else ""
            columns[found % 2].append(
                '<action name="%d" string="%s" view_mode="%s"%s%s/>'
                % (action.id, label, view_mode, domain_attr, context_attr))
            found += 1
        if not found:
            return False

        arch = (
            '<form string="Binance Dashboard">'
            '<board style="1-1">'
            "<column>%s</column>"
            "<column>%s</column>"
            "</board>"
            "</form>" % ("".join(columns[0]), "".join(columns[1]))
        )
        view.write({"arch": arch})
        _logger.info("v_binance: dashboard diisi %d aksi", found)
        return True
