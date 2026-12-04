# -*- coding: utf-8 -*-
import logging
import time
from datetime import datetime, timedelta, timezone

from odoo import api, fields, models

from . import scanner
from .binance_client import BinanceError

_logger = logging.getLogger(__name__)


class VBinanceTrend(models.Model):
    _name = "v_binance.trend"
    _description = "Peringkat Tren 7 Hari"
    _order = "date desc, side, rank"

    date = fields.Date(string="Tanggal", required=True, index=True,
                       help="Tanggal candle harian terakhir yang dipakai (UTC).")
    symbol_id = fields.Many2one("v_binance.symbol", string="Simbol",
                                required=True, ondelete="cascade", index=True)
    side = fields.Selection(
        [("gainer", "Naik"), ("loser", "Turun")],
        string="Arah", required=True, index=True)
    rank = fields.Integer(string="Peringkat", required=True)
    change_pct = fields.Float(
        string="Perubahan 7 Hari (%)", digits=(10, 4), aggregator="avg")
    close_first = fields.Float(string="Harga 7 Hari Lalu", digits=(16, 8))
    close_last = fields.Float(string="Harga Terakhir", digits=(16, 8))
    bars = fields.Integer(string="Candle Harian")
    vol_24h_m = fields.Float(string="Turnover 24 Jam (juta)", digits=(16, 2))
    is_perpetual = fields.Boolean(
        string="Perpetual", default=False, index=True,
        help="Simbol punya kontrak perpetual Binance (dipakai untuk daftar turun).")
    is_latest = fields.Boolean(string="Snapshot Terakhir", index=True, default=False)
    name = fields.Char(compute="_compute_name", store=True)
    label = fields.Char(string="Label Grafik", compute="_compute_label", store=True,
                        help="Simbol + persentase 7 hari untuk label grafik.")

    if hasattr(models, "Constraint"):  # Odoo >= 18.1
        _trend_uniq = models.Constraint(
            "UNIQUE (date, symbol_id)",
            "Satu simbol hanya boleh muncul sekali per tanggal.")
    else:  # Odoo 18.0
        _sql_constraints = [
            ("v_binance_trend_uniq", "unique(date, symbol_id)",
             "Satu simbol hanya boleh muncul sekali per tanggal."),
        ]

    @api.depends("symbol_id", "change_pct")
    def _compute_label(self):
        for row in self:
            row.label = "%s %+.2f%%" % (row.symbol_id.name or "", row.change_pct or 0.0)

    @api.depends("date", "symbol_id", "change_pct")
    def _compute_name(self):
        for row in self:
            row.name = "%s %s %+.2f%%" % (
                row.date or "", row.symbol_id.name or "", row.change_pct or 0.0)

    # ------------------------------------------------------------------ data
    @api.model
    def _config(self):
        params = self.env["ir.config_parameter"].sudo()
        return {
            "min_turnover": float(params.get_param(
                "v_binance.trend_min_turnover", 1_000_000) or 1_000_000),
            "top_n": int(params.get_param("v_binance.trend_top", 50) or 50),
        }

    @api.model
    def _run_snapshot(self, end_date=None, top_n=None, min_turnover=None):
        """Hitung dan simpan peringkat 7 hari untuk ``end_date`` (default kemarin)."""
        cfg = self._config()
        if end_date is None:
            end_date = fields.Date.context_today(self) - timedelta(days=1)
        if hasattr(end_date, "date"):
            end_date = end_date.date()

        client = self.env["v_binance.run"]._client()
        excluded = self._stock_bases()
        perps = scanner.perpetual_symbols(self.env)
        outcome = scanner.trend_snapshot(
            client, end_date,
            min_turnover=min_turnover or cfg["min_turnover"],
            top_n=top_n or cfg["top_n"],
            excluded_bases=excluded,
            perpetual_symbols=perps)

        self.search([("date", "=", end_date)]).unlink()
        evaluated = outcome.get("all") or outcome["rows"]
        symbols = self.env["v_binance.symbol"]._ensure_symbols(
            [row["symbol"] for row in evaluated],
            prices={row["symbol"]: row["close_last"] for row in evaluated},
            volumes={row["symbol"]: row["vol_24h_m"] for row in evaluated})
        # simpan % 7 hari ke master simbol -> dipakai label semua grafik
        for row in evaluated:
            symbols[row["symbol"]].change_7d_pct = row["change_pct"]

        values = [{
            "date": end_date,
            "symbol_id": symbols[row["symbol"]].id,
            "side": row["side"],
            "rank": row["rank"],
            "change_pct": row["change_pct"],
            "close_first": row["close_first"],
            "close_last": row["close_last"],
            "bars": row["bars"],
            "vol_24h_m": row["vol_24h_m"],
            "is_perpetual": bool(row.get("is_perpetual")),
            "is_latest": True,
        } for row in outcome["rows"]]
        if values:
            self.search([("is_latest", "=", True)]).write({"is_latest": False})
            self.create(values)
        _logger.info("v_binance trend %s: %d kandidat (%d token saham difilter), "
                     "%d dievaluasi, %d baris", end_date, outcome["candidates"],
                     len(excluded), outcome["evaluated"], len(values))
        return len(values)

    @api.model
    def _stock_bases(self):
        """Base token saham/ETF (tag bStocks), di-cache di ir.config_parameter."""
        params = self.env["ir.config_parameter"].sudo()
        cached = params.get_param("v_binance.stock_bases") or ""
        stamp = float(params.get_param("v_binance.stock_bases_ts") or 0)
        if cached and time.time() - stamp < 7 * 86400:
            return set(filter(None, cached.split(",")))
        bases = scanner.fetch_stock_bases()
        if bases:
            params.set_param("v_binance.stock_bases", ",".join(sorted(bases)))
            params.set_param("v_binance.stock_bases_ts", str(int(time.time())))
            return bases
        return set(filter(None, cached.split(",")))

    @api.model
    def action_stock_bases(self):
        """Daftar base token saham yang difilter (untuk pemeriksaan)."""
        return sorted(self._stock_bases())

    @api.model
    def action_run_snapshot(self, end_date=None):
        """Snapshot manual; ``end_date`` boleh string 'YYYY-MM-DD'."""
        if isinstance(end_date, str):
            end_date = fields.Date.to_date(end_date)
        created = self._run_snapshot(end_date=end_date)
        return {"created": created}

    @api.model
    def _ensure_daily_snapshot(self):
        """Dipanggil cron: buat snapshot sekali per hari (kemarin, UTC)."""
        day = (datetime.now(timezone.utc) - timedelta(days=1)).date()
        if self.search_count([("date", "=", day)]):
            return 0
        try:
            return self._run_snapshot(end_date=day)
        except BinanceError as exc:
            _logger.warning("v_binance trend: gagal mengambil data (%s)", exc)
            return 0
