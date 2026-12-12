# -*- coding: utf-8 -*-
"""Dashboard sinyal cepat 15M: bullish dan bearish dari candle terakhir."""
import logging
from datetime import datetime, timedelta

from odoo import api, fields, models

from . import scanner

_logger = logging.getLogger(__name__)


class VBinanceFast(models.Model):
    _name = "v_binance.fast"
    _description = "Sinyal 15 Menit"
    _order = "candle_time desc, direction, rank"

    candle_time = fields.Datetime(string="Candle 15M", required=True, index=True)
    symbol_id = fields.Many2one("v_binance.symbol", string="Simbol",
                                required=True, ondelete="cascade", index=True)
    direction = fields.Selection(
        [("up", "Bullish"), ("down", "Bearish")], string="Arah",
        required=True, index=True)
    rank = fields.Integer(string="Peringkat", required=True)
    adx = fields.Float(string="ADX", digits=(8, 4), aggregator="avg")
    plus_di = fields.Float(string="+DI", digits=(8, 4), aggregator="avg")
    minus_di = fields.Float(string="-DI", digits=(8, 4), aggregator="avg")
    macd = fields.Float(string="MACD", digits=(16, 8), aggregator="avg")
    hist = fields.Float(string="Histogram", digits=(16, 8), aggregator="avg")
    change_pct = fields.Float(string="Perubahan (%)", digits=(10, 4), aggregator="avg")
    is_perpetual = fields.Boolean(string="Perpetual", default=False, index=True)
    is_latest = fields.Boolean(string="Snapshot Terakhir", default=False, index=True)
    name = fields.Char(compute="_compute_name", store=True)

    @api.depends("symbol_id", "direction", "adx", "is_perpetual")
    def _compute_name(self):
        for row in self:
            row.name = "%s%s %s (ADX %.2f)" % (
                row.symbol_id.name or "",
                " PERP" if row.is_perpetual else "",
                "BULL" if row.direction == "up" else "BEAR",
                row.adx or 0.0)

    # ------------------------------------------------------------- snapshot
    @api.model
    def _config(self):
        params = self.env["ir.config_parameter"].sudo()
        return {
            "top": int(params.get_param("v_binance.fast_top", 5) or 5),
            "universe": int(params.get_param("v_binance.fast_universe", 200) or 200),
            "min_turnover": float(params.get_param(
                "v_binance.fast_min_turnover", 3_000_000) or 3_000_000),
            "max_age_minutes": int(params.get_param(
                "v_binance.fast_max_age_minutes", 60) or 60),
        }

    @api.model
    def _expire_stale(self, minutes=None):
        if minutes is None:
            minutes = self._config()["max_age_minutes"]
        limit = fields.Datetime.now() - timedelta(minutes=minutes)
        stale = self.search([("is_latest", "=", True), ("candle_time", "<", limit)])
        if stale:
            stale.write({"is_latest": False})
        return len(stale)

    @api.model
    def action_expire_stale(self):
        return {"expired": self._expire_stale()}

    @api.model
    def _latest_closed_candle(self, minutes=15):
        """Waktu buka candle terakhir yang sudah close (UTC, naive).

        Dihitung dari jam server tanpa memanggil API, sehingga cron per menit
        bisa langsung tahu kapan ada candle baru tanpa memindai ulang.
        """
        now = fields.Datetime.now()
        floored = now.replace(second=0, microsecond=0)
        floored -= timedelta(minutes=floored.minute % minutes)
        return floored - timedelta(minutes=minutes)

    # ------------------------------------------------- penanda candle terpindai
    @api.model
    def _last_scanned(self):
        """Candle yang terakhir selesai dipindai (bukan candle sinyal terakhir)."""
        value = self.env["ir.config_parameter"].sudo().get_param(
            "v_binance.fast_last_candle", "")
        if not value:
            return None
        try:
            return fields.Datetime.to_datetime(value)
        except (TypeError, ValueError):
            # parameter rusak/format lama: anggap belum pernah memindai
            return None

    @api.model
    def _mark_scanned(self, candle):
        self.env["ir.config_parameter"].sudo().set_param(
            "v_binance.fast_last_candle", fields.Datetime.to_string(candle))

    @api.model
    def _run_snapshot(self, force=False):
        cfg = self._config()
        expected = self._latest_closed_candle()
        if not force:
            last = self._last_scanned()
            if last and last >= expected:
                return 0
        self._expire_stale(cfg["max_age_minutes"])
        client = self.env["v_binance.run"]._client()
        try:
            excluded = self.env["v_binance.trend"]._stock_bases()
            futures = scanner.futures_client(self.env)
            rows = scanner.fast_scan(
                client, min_turnover=cfg["min_turnover"],
                universe=cfg["universe"], excluded_bases=excluded,
                futures_client=futures)
        except Exception:  # noqa: BLE001
            _logger.exception("v_binance fast: gagal memindai")
            self.search([("is_latest", "=", True)]).write({"is_latest": False})
            return 0

        if not rows:
            # Candle baru tidak menghasilkan sinyal: snapshot lama tidak boleh
            # bertahan sampai 60 menit, karena chart 15M sudah berubah arah.
            self.search([("is_latest", "=", True)]).write({"is_latest": False})
            self._mark_scanned(expected)
            _logger.info("v_binance fast %s: tidak ada sinyal", expected)
            return 0
        previous = {(line.symbol_id.id, line.direction)
                    for line in self.search([("is_latest", "=", True)])}
        candle = max(row["candle_time"] for row in rows if row.get("candle_time"))
        self.search([("is_latest", "=", True)]).write({"is_latest": False})
        self.search([("candle_time", "=", candle)]).unlink()

        values = []
        for direction in ("up", "down"):
            for position, row in enumerate(
                    scanner.pick_fast(rows, direction, cfg["top"]), start=1):
                values.append({
                    "candle_time": candle,
                    "symbol_id": self.env["v_binance.symbol"]._ensure_symbols(
                        [row["symbol"]])[row["symbol"]].id,
                    "direction": direction,
                    "rank": position,
                    "adx": row["adx"], "plus_di": row["plus_di"],
                    "minus_di": row["minus_di"], "macd": row["macd"],
                    "hist": row["hist"], "is_perpetual": row["is_perpetual"],
                    "change_pct": row.get("change_pct") or 0.0,
                    "is_latest": True,
                })
        created = self.browse(self.create(values).ids) if values else self.browse()
        if candle >= expected:
            self._mark_scanned(expected)
        _logger.info("v_binance fast %s: %d simbol, %d baris", candle, len(rows), len(created))

        # notifikasi hanya untuk entri yang benar-benar baru (bukan snapshot pertama)
        if previous and created:
            def _rows(direction):
                fresh = created.filtered(
                    lambda line: line.direction == direction
                    and (line.symbol_id.id, direction) not in previous)
                return [{"symbol": line.symbol_id.name, "adx": line.adx,
                         "hist": line.hist, "is_perpetual": line.is_perpetual,
                         "change_pct": line.change_pct}
                        for line in fresh]

            self.env["v_binance.telegram"].notify_groups(
                _rows("up"), _rows("down"), candle)
        return len(created)

    @api.model
    def action_run_snapshot(self):
        """Hitung ulang paksa (tombol/RPC), tanpa menunggu candle baru."""
        return {"created": self._run_snapshot(force=True)}

    @api.model
    def _cron_snapshot(self):
        """Dipanggil cron tiap menit: hanya memindai bila ada candle 15M baru."""
        created = self._run_snapshot()
        if created:
            _logger.info("v_binance fast: %d sinyal baru dikirim", created)
        return True
