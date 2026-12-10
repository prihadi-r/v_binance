# -*- coding: utf-8 -*-
"""Sinyal tren kuat: 5 strong uptrend dan 5 strong downtrend.

Sebuah koin dianggap layak hanya bila **6H, 1D, dan 1W** berada pada kondisi
yang sama (konfluensi):

* ADX menembus 20 dari bawah, **atau** sudah >= 20 pada 3 bar terakhir
* +DI di atas -DI (uptrend) atau di bawah -DI (downtrend)
* histogram MACD hijau = MACD di atas signal (uptrend), merah = di bawah signal

Peringkat memakai jumlah timeframe yang cocok, lalu ADX 1D tertinggi.
"""
import logging
from datetime import datetime, timedelta

from odoo import api, fields, models

from . import scanner

_logger = logging.getLogger(__name__)

REQUIRED_TIMEFRAMES = ("6H", "1D", "1W")


class VBinanceStrong(models.Model):
    _name = "v_binance.strong"
    _description = "Sinyal Tren Kuat"
    _order = "date desc, direction, rank"

    date = fields.Date(string="Tanggal", required=True, index=True)
    symbol_id = fields.Many2one("v_binance.symbol", string="Simbol",
                                required=True, ondelete="cascade", index=True)
    direction = fields.Selection(
        [("up", "Strong Uptrend"), ("down", "Strong Downtrend")],
        string="Arah", required=True, index=True)
    rank = fields.Integer(string="Peringkat", required=True)
    match_count = fields.Integer(
        string="TF Cocok", default=0,
        help="Berapa dari 6H/1D/1W yang memenuhi seluruh kriteria (0-3).")
    score = fields.Integer(
        string="Skor", default=0,
        help="Jumlah kondisi terpenuhi di ketiga TF (maks 12): ADX tembus 20, "
             "arah DI, MACD tembus 0, warna histogram.")
    detail = fields.Char(string="Rincian per TF")
    adx = fields.Float(string="ADX 1D", digits=(8, 4), aggregator="avg")
    plus_di = fields.Float(string="+DI 1D", digits=(8, 4), aggregator="avg")
    minus_di = fields.Float(string="-DI 1D", digits=(8, 4), aggregator="avg")
    macd = fields.Float(string="MACD 1D", digits=(16, 8), aggregator="avg")
    hist = fields.Float(string="Histogram 1D", digits=(16, 8), aggregator="avg")
    candle_6h = fields.Datetime(
        string="Candle 6H", index=True,
        help="Waktu buka candle 6H yang menjadi dasar snapshot ini.")
    dir3 = fields.Char(
        string="3 Candle Harian",
        help="Arah tiga candle harian terakhir (G=hijau, R=merah). Sinyal hanya "
             "tampil bila ketiganya searah dengan arah sinyal.")
    adx_6h = fields.Float(string="ADX 6H", digits=(8, 4), aggregator="avg")
    hist_6h = fields.Float(string="Histogram 6H", digits=(16, 8), aggregator="avg")
    adx_1w = fields.Float(string="ADX 1W", digits=(8, 4), aggregator="avg")
    hist_1w = fields.Float(string="Histogram 1W", digits=(16, 8), aggregator="avg")
    is_perpetual = fields.Boolean(string="Perpetual", default=False, index=True,
                                  help="Diperdagangkan sebagai kontrak perpetual Binance.")
    is_latest = fields.Boolean(string="Snapshot Terakhir", default=False, index=True)
    name = fields.Char(compute="_compute_name", store=True)

    if hasattr(models, "Constraint"):
        _strong_uniq = models.Constraint(
            "UNIQUE (date, symbol_id, direction)",
            "Satu simbol hanya boleh muncul sekali per tanggal dan arah.")
    else:
        _sql_constraints = [
            ("v_binance_strong_uniq", "unique(date, symbol_id, direction)",
             "Satu simbol hanya boleh muncul sekali per tanggal dan arah."),
        ]

    @api.depends("symbol_id", "direction", "adx_6h", "adx", "is_perpetual")
    def _compute_name(self):
        for row in self:
            adx = row.adx_6h or row.adx or 0.0
            row.name = "%s%s %s (ADX6H %.2f)" % (
                row.symbol_id.name or "",
                " PERP" if row.is_perpetual else "",
                "UP" if row.direction == "up" else "DOWN",
                adx)

    # ------------------------------------------------------------- snapshot
    @api.model
    def _config(self):
        params = self.env["ir.config_parameter"].sudo()
        return {
            # berapa TF yang WAJIB memenuhi seluruh kriteria (1..3).
            # default 3 = 6H, 1D, dan 1W semuanya harus lolos; tidak ada pengecualian.
            "required": int(params.get_param("v_binance.strong_required_tf", 0) or 0),
            "mode": params.get_param("v_binance.strong_mode", "entry") or "entry",
            "entry_tf": params.get_param("v_binance.strong_entry_tf", "1D") or "1D",
            "top": int(params.get_param("v_binance.strong_top", 5) or 5),
            "lookback": int(params.get_param("v_binance.strong_lookback", 5) or 5),
            "min_turnover": float(params.get_param(
                "v_binance.strong_min_turnover", 1_000_000) or 1_000_000),
            "universe": int(params.get_param("v_binance.strong_universe", 200) or 200),
            # sinyal lebih tua dari ini dianggap usang dan tidak ditampilkan
            "max_age_hours": int(params.get_param("v_binance.strong_max_age_hours", 12) or 12),
        }

    @api.model
    def _expire_stale(self, hours=None):
        """Cabut is_latest pada sinyal yang candle 6H-nya sudah terlalu tua.

        Dashboard hanya menampilkan ``is_latest = True``, sehingga baris yang
        tertinggal (mis. cron berhenti) tidak lagi tampil sebagai sinyal aktif.
        """
        if hours is None:
            hours = self._config()["max_age_hours"]
        limit = fields.Datetime.now() - timedelta(hours=hours)
        stale = self.search([("is_latest", "=", True), ("candle_6h", "<", limit)])
        if stale:
            stale.write({"is_latest": False})
            _logger.info("v_binance strong: %d sinyal kedaluwarsa (>%d jam)",
                         len(stale), hours)
        return len(stale)

    @api.model
    def action_expire_stale(self):
        """Entry point publik (RPC/tombol): cabut sinyal yang sudah usang."""
        return {"expired": self._expire_stale()}

    @api.model
    def _cron_expire(self):
        """Entry point cron: cabut sinyal yang lebih tua dari batas."""
        self._expire_stale()
        return True

    @api.model
    def _run_snapshot(self):
        cfg = self._config()
        self._expire_stale(cfg["max_age_hours"])
        client = self.env["v_binance.run"]._client()
        try:
            stock_bases = self.env["v_binance.trend"]._stock_bases()
            futures = scanner.futures_client(self.env)
            rows = scanner.strong_scan(
                client, lookback=cfg["lookback"],
                min_turnover=cfg["min_turnover"], universe=cfg["universe"],
                excluded_bases=stock_bases, futures_client=futures)
        except Exception:  # noqa: BLE001 - cron tidak boleh mati
            _logger.exception("v_binance strong: gagal memindai")
            # jangan biarkan hasil lama tampil seolah masih berlaku
            self.search([("is_latest", "=", True)]).write({"is_latest": False})
            return 0

        # basis waktu = candle 6H (paling cepat berubah)
        def _six(row):
            return (row.get("tf_metrics") or {}).get("6H") or {}

        date = next((_six(row).get("date") for row in rows if _six(row).get("date")), None)
        if not date:
            date = next((row.get("date") for row in rows if row.get("date")), None)
        if not date:
            return 0

        self.search([("is_latest", "=", True)]).write({"is_latest": False})
        self.search([("date", "=", date)]).unlink()

        values = []
        for direction in ("up", "down"):
            for position, row in enumerate(
                    scanner.rank_strong(rows, direction, cfg["top"], cfg["required"],
                                        cfg["mode"], cfg["entry_tf"]),
                    start=1):
                flags = row["flags"][direction]
                metrics = row.get("tf_metrics") or {}
                six = metrics.get("6H") or {}
                week = metrics.get("1W") or {}
                values.append({
                    "date": date,
                    "candle_6h": six.get("candle_time") or False,
                    "adx_6h": six.get("adx") or 0.0,
                    "hist_6h": six.get("hist") or 0.0,
                    "adx_1w": week.get("adx") or 0.0,
                    "hist_1w": week.get("hist") or 0.0,
                    "symbol_id": self.env["v_binance.symbol"]._ensure_symbols(
                        [row["symbol"]])[row["symbol"]].id,
                    "direction": direction,
                    "rank": position,
                    "match_count": flags["full"],
                    "score": flags["score"],
                    "detail": flags["detail"],
                    "adx": row["adx"], "plus_di": row["plus_di"],
                    "minus_di": row["minus_di"], "macd": row["macd"],
                    "hist": row["hist"], "is_latest": True,
                    "dir3": row.get("dir3"),
                    "is_perpetual": bool(row.get("is_perpetual")),
                })
        if values:
            self.create(values)
        _logger.info("v_binance strong %s: %d simbol dipindai, %d baris",
                     date, len(rows), len(values))
        return len(values)

    @api.model
    def action_probe(self):
        """Penanda versi kode: dipakai untuk memastikan modul baru sudah termuat."""
        return "strong-v19-tg-groups"

    @api.model
    def action_run_snapshot(self):
        return {"created": self._run_snapshot()}
