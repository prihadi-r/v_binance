# -*- coding: utf-8 -*-
from datetime import datetime, timezone

from odoo import api, fields, models
from odoo.exceptions import UserError

from . import scanner


class VBinanceTimeframe(models.Model):
    _name = "v_binance.timeframe"
    _description = "Binance Timeframe"
    _order = "sequence, code"

    code = fields.Char(string="Kode", required=True, size=8, copy=False,
                       help="6H, 1D, 1W atau 1M.")
    name = fields.Char(string="Nama", required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(string="Aktif", default=True)

    interval = fields.Char(
        string="Interval Binance", required=True, default="6h", size=8,
        help="Nilai untuk parameter interval klines: 6h, 1d, 1w, 1M. "
             "Perhatikan '1M' = bulan, '1m' = menit.")
    limit = fields.Integer(string="Jumlah Candle", default=1000,
                           help="Binance maksimum 1000 candle per permintaan.")
    min_bars = fields.Integer(
        string="Minimal Bar", default=300,
        help="Candle closed minimum sebelum indikator dianggap matang. "
             "Di bawah ~80 bar, galat ADX sudah di atas 3%.")
    top_n = fields.Integer(string="Jumlah Simbol", default=20,
                           help="Universe: N pasangan teratas menurut turnover 24 jam.")

    # --- parameter filter (lihat REVIEW.md untuk asal angkanya)
    macd_pct_max = fields.Float(
        string="Batas |MACD %|", default=3.0, digits=(5, 2),
        help="MACD dinormalisasi: 100 * MACD / harga. Batas simetris, satuan persen. "
             "p50 |MACD%| terukur: 6H 0.95, 1D 2.65, 1W 7.9, 1M 12.9.")
    adx_band = fields.Boolean(string="Pakai Band ADX", default=True)
    adx_min = fields.Float(string="ADX Min", default=0.0, digits=(5, 2))
    adx_max = fields.Float(string="ADX Maks", default=25.0, digits=(5, 2),
                           help="ADX <= 20 hanya terjadi pada 6.5% bar 1M "
                                "(median ADX 1M = 34), karena itu band dimatikan di 1M.")
    slope_bars = fields.Integer(
        string="Slope (bar)", default=1,
        help="Perbandingan 'naik' terhadap berapa bar ke belakang. 1M memakai 2 bar "
             "karena 1 bar = 1 bulan.")

    cross_lookback = fields.Integer(
        string="Lookback Crossing", default=5,
        help="Berapa bar ke belakang sebuah tembusan (ADX 20 / MACD 0) masih dianggap "
             "sinyal baru. 3 = tembusan pada bar ini atau dua bar sebelumnya.")
    buffer_s = fields.Integer(
        string="Buffer (detik)", default=15,
        help="Jeda setelah candle close sebelum scan, agar exchange sudah menutup candle.")

    last_run_id = fields.Many2one("v_binance.run", string="Scan Terakhir",
                                  compute="_compute_last_run")
    run_ids = fields.One2many("v_binance.run", "timeframe_id", string="Riwayat Scan")
    run_count = fields.Integer(compute="_compute_statistics")
    matched_count = fields.Integer(compute="_compute_statistics")
    next_candle = fields.Datetime(string="Candle Berikutnya", compute="_compute_next_candle")
    last_matched = fields.Char(string="Sinyal Terakhir", compute="_compute_statistics")

    if hasattr(models, "Constraint"):  # Odoo >= 18.1
        _code_uniq = models.Constraint(
            "UNIQUE (code)", "Kode timeframe harus unik.")
    else:  # Odoo 18.0
        _sql_constraints = [
            ("v_binance_timeframe_code_uniq", "unique(code)",
             "Kode timeframe harus unik."),
        ]

    # ------------------------------------------------------------ computed
    def _compute_last_run(self):
        for timeframe in self:
            timeframe.last_run_id = timeframe.run_ids[:1]

    @api.depends("run_ids", "run_ids.matched", "run_ids.candle_time")
    def _compute_statistics(self):
        for timeframe in self:
            runs = timeframe.run_ids
            timeframe.run_count = len(runs)
            timeframe.matched_count = sum(runs.mapped("matched"))
            last = runs[:1]
            timeframe.last_matched = (
                "%s — %d sinyal" % (last.candle_time.strftime("%Y-%m-%d %H:%M"),
                                    last.matched) if last else False)

    def _compute_next_candle(self):
        now = datetime.now(timezone.utc)
        for timeframe in self:
            try:
                timeframe.next_candle = scanner.next_close(
                    timeframe.code, now).replace(tzinfo=None)
            except ValueError:
                timeframe.next_candle = False

    # ------------------------------------------------------------- helpers
    def _scanner_config(self) -> dict:
        """Konfigurasi yang dipakai lapisan scanner (dict biasa)."""
        self.ensure_one()
        return {
            "code": self.code,
            "interval": self.interval,
            "limit": self.limit,
            "min_bars": self.min_bars,
            "top_n": self.top_n,
            "macd_pct_max": self.macd_pct_max,
            "adx_band": self.adx_band,
            "adx_min": self.adx_min,
            "adx_max": self.adx_max,
            "slope_bars": self.slope_bars,
            "buffer_s": self.buffer_s,
            "cross_lookback": self.cross_lookback,
        }

    def _last_closed_candle(self) -> datetime:
        self.ensure_one()
        return scanner.last_closed_start(self.code, datetime.now(timezone.utc))

    # -------------------------------------------------------------- actions
    def action_scan_now(self):
        """Scan manual untuk candle closed terakhir."""
        run_model = self.env["v_binance.run"]
        runs = self.browse()
        for timeframe in self:
            runs |= run_model._scan_timeframe(timeframe, force=True)
        if not runs:
            raise UserError("Tidak ada timeframe yang bisa dipindai.")
        return {
            "type": "ir.actions.act_window",
            "name": "Hasil Scan",
            "res_model": "v_binance.run",
            "view_mode": "list,form",
            "domain": [("id", "in", runs.ids)],
        }

    def action_backfill(self):
        """Bangun deret waktu untuk N candle terakhir (mengisi grafik)."""
        return {
            "type": "ir.actions.act_window",
            "name": "Backfill Riwayat",
            "res_model": "v_binance.backfill.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_timeframe_ids": [(6, 0, self.ids)]},
        }

    def action_open_runs(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "Scan %s" % self.code,
            "res_model": "v_binance.run",
            "view_mode": "list,graph,form",
            "domain": [("timeframe_id", "=", self.id)],
            "context": {"default_timeframe_id": self.id},
        }
