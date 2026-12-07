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
from datetime import timedelta

from xml.sax.saxutils import escape

from odoo import api, models

_logger = logging.getLogger(__name__)

_MONTHS = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun",
           "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]


def _fmt(day):
    return "%d %s" % (day.day, _MONTHS[day.month - 1])


_MATCHED_DOMAIN = "[('matched', '=', True)]"
_TOP5_DAILY = "[('rank', '<=', 5), ('timeframe_code', '=', '1D')]"
_TREND_GAINERS = "[('is_latest', '=', True), ('side', '=', 'gainer')]"
_TREND_LOSERS = "[('is_latest', '=', True), ('side', '=', 'loser')]"
_TREND_ALL = "[('is_latest', '=', True)]"

# domain wajib ditulis pada atribut <action>: board.BoardAction hanya membaca
# atribut itu, bukan domain milik record act_window.
CHART_TOP = 10          # jumlah batang di dashboard (tabel tetap memuat 50+50)


def _period_label(env):
    trend = env["v_binance.trend"].search([("is_latest", "=", True)], limit=1)
    if not trend:
        return ""
    end = trend.date
    start = end - timedelta(days=7)
    return "%s–%s %s" % (_fmt(start), _fmt(end), end.year)


def dashboard_layout(env):
    """Widget dashboard; judul menyebut satuan, periode, dan jumlah."""
    suffix = (" · " + _period_label(env)) if _period_label(env) else ""
    top = CHART_TOP
    # (kolom, xmlid, view_mode, label, domain, context)
    return [
        (0, "action_v_binance_dash_gainers", "graph",
         "Tren 7 Hari Naik (%%)%s · Top %d" % (suffix, top),
         "[('is_latest', '=', True), ('side', '=', 'gainer'), ('rank', '<=', %d)]" % top, None),
        (1, "action_v_binance_dash_losers", "graph",
         "Tren 7 Hari Turun (%%)%s · Top %d" % (suffix, top),
         "[('is_latest', '=', True), ('side', '=', 'loser'), "
         "('is_perpetual', '=', True), ('rank', '<=', %d)]" % top, None),
        (0, "action_v_binance_dash_gainers_list", "list",
         "Peringkat 50 Naik (lengkap)%s" % suffix, _TREND_GAINERS, None),
        (1, "action_v_binance_dash_losers_list", "list",
         "Peringkat 50 Turun (lengkap) · Perpetual%s" % suffix,
         "[('is_latest', '=', True), ('side', '=', 'loser'), "
         "('is_perpetual', '=', True)]", None),
        (0, "action_v_binance_dash_macd", "graph", "MACD % Top 5 (1D)", _TOP5_DAILY, None),
        (1, "action_v_binance_dash_runs", "list", "Scan Terakhir", None, None),
    ]


STRONG_LAYOUT = [
    (0, "action_v_binance_strong_up", "list", "5 Strong Uptrend",
     "[('is_latest', '=', True), ('direction', '=', 'up')]"),
    (1, "action_v_binance_strong_down", "list", "5 Strong Downtrend",
     "[('is_latest', '=', True), ('direction', '=', 'down')]"),
]


FAST_LAYOUT = [
    (0, "action_v_binance_fast_bull", "list", "5 Bullish 15M",
     "[('is_latest', '=', True), ('direction', '=', 'up')]"),
    (1, "action_v_binance_fast_bear", "list", "5 Bearish 15M",
     "[('is_latest', '=', True), ('direction', '=', 'down')]"),
]


class VBinanceDashboard(models.AbstractModel):
    _name = "v_binance.dashboard"
    _description = "Binance Dashboard Builder"

    @api.model
    def _reset_custom_views(self, view, arch):
        """Buat custom view per user agar tombol Change Layout berfungsi.

        Odoo 18.2 gagal menyimpan layout bila pengguna belum punya custom view
        (``edit_custom() missing custom_id``). Custom view lama dihapus lebih
        dulu supaya susunan terbaru dari modul yang dipakai.
        """
        custom = self.env["ir.ui.view.custom"].sudo()
        custom.search([("ref_id", "=", view.id)]).unlink()
        users = self.env["res.users"].sudo().search([
            ("share", "=", False), ("active", "=", True)])
        for user in users:
            if not user.has_group("v_binance.group_v_binance_user"):
                continue
            custom.create({"user_id": user.id, "ref_id": view.id, "arch": arch})

    @api.model
    def rebuild_fast(self):
        """Susun dashboard 'Sinyal 15M' (5 bullish + 5 bearish)."""
        try:
            view = self.env.ref("v_binance.view_v_binance_fast_board_form")
        except ValueError:  # pragma: no cover
            return False
        columns = {0: [], 1: []}
        found = 0
        for column, xmlid, view_mode, label, domain in FAST_LAYOUT:
            try:
                action = self.env.ref("v_binance.%s" % xmlid)
            except ValueError:
                continue
            columns[column % 2].append(
                '<action name="%d" string="%s" view_mode="%s" domain="%s" context="{}"/>'
                % (action.id, label, view_mode, escape(domain)))
            found += 1
        if not found:
            return False
        arch = ('<form string="Sinyal 15M"><board style="1-1">'
                "<column>%s</column><column>%s</column></board></form>"
                % ("".join(columns[0]), "".join(columns[1])))
        view.write({"arch": arch})
        self._reset_custom_views(view, arch)
        _logger.info("v_binance: dashboard 15M diisi %d aksi", found)
        return True

    @api.model
    def rebuild_strong(self):
        """Susun dashboard 'Sinyal Tren Kuat' (5 up + 5 down)."""
        try:
            view = self.env.ref("v_binance.view_v_binance_strong_board_form")
        except ValueError:  # pragma: no cover
            _logger.warning("v_binance: view dashboard sinyal kuat tidak ditemukan")
            return False

        columns = {0: [], 1: []}
        found = 0
        for column, xmlid, view_mode, label, domain in STRONG_LAYOUT:
            try:
                action = self.env.ref("v_binance.%s" % xmlid)
            except ValueError:
                continue
            columns[column % 2].append(
                '<action name="%d" string="%s" view_mode="%s" domain="%s" context="{}"/>'
                % (action.id, label, view_mode, escape(domain)))
            found += 1
        if not found:
            return False

        arch = ('<form string="Sinyal Tren Kuat"><board style="1-1">'
                "<column>%s</column><column>%s</column></board></form>"
                % ("".join(columns[0]), "".join(columns[1])))
        view.write({"arch": arch})
        self._reset_custom_views(view, arch)
        _logger.info("v_binance: dashboard sinyal kuat diisi %d aksi", found)
        return True

    @api.model
    def rebuild(self):
        try:
            view = self.env.ref("v_binance.view_v_binance_board_form")
        except ValueError:  # pragma: no cover - view selalu ada di data
            _logger.warning("v_binance: view dashboard tidak ditemukan")
            return False

        columns = {0: [], 1: []}
        found = 0
        for column, xmlid, view_mode, label, domain, context in dashboard_layout(self.env):
            try:
                action = self.env.ref("v_binance.%s" % xmlid)
            except ValueError:
                continue
            domain_attr = (' domain="%s"' % escape(domain)) if domain else ""
            # context="{}" selalu ditulis: board menyimpan atribut ini apa adanya,
            # dan "null" membuat makeContext() gagal saat dashboard dimuat ulang.
            context_attr = ' context="%s"' % escape(context or "{}")
            columns[column % 2].append(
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
        self._reset_custom_views(view, arch)
        _logger.info("v_binance: dashboard diisi %d aksi", found)
        return True
