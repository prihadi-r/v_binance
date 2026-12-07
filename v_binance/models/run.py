# -*- coding: utf-8 -*-
import logging
from datetime import datetime, timedelta, timezone

from odoo import api, fields, models
from odoo.exceptions import UserError

from .binance_client import DEFAULT_BASE_URL, BinanceClient, BinanceError
from . import scanner

_logger = logging.getLogger(__name__)


class VBinanceRun(models.Model):
    _name = "v_binance.run"
    _description = "Binance Scan Run"
    _order = "candle_time desc, timeframe_id"
    _rec_name = "name"

    name = fields.Char(string="Scan", compute="_compute_name", store=True)
    timeframe_id = fields.Many2one("v_binance.timeframe", string="Timeframe",
                                   required=True, ondelete="cascade", index=True)
    timeframe_code = fields.Char(related="timeframe_id.code", store=True, index=True)
    candle_time = fields.Datetime(
        string="Candle", required=True, index=True,
        help="Waktu buka candle (UTC) yang dianalisis. Selalu candle yang sudah close.")
    state = fields.Selection(
        [("running", "Berjalan"), ("done", "Selesai"), ("error", "Gagal")],
        string="Status", default="done", required=True, index=True)
    source = fields.Selection(
        [("cron", "Terjadwal"), ("manual", "Manual"), ("backfill", "Backfill")],
        string="Sumber", default="cron", required=True)
    scanned = fields.Integer(string="Dipindai", default=0)
    matched = fields.Integer(string="Sinyal", default=0)
    skipped = fields.Integer(string="Dilewati", default=0)
    duration = fields.Float(string="Durasi (detik)", digits=(8, 2))
    match_rate = fields.Float(string="Rasio Sinyal (%)", compute="_compute_match_rate",
                              store=True, digits=(5, 2))
    # agregat per candle: satu deret per timeframe, dipakai grafik dashboard.
    # Ditulis eksplisit (bukan computed) supaya pasti muncul sebagai measure graph.
    avg_macd_pct = fields.Float(string="MACD % rata-rata", digits=(10, 4),
                                aggregator="avg")
    avg_adx = fields.Float(string="ADX rata-rata", digits=(8, 2), aggregator="avg")
    log = fields.Text(string="Catatan")
    line_ids = fields.One2many("v_binance.line", "run_id", string="Hasil Simbol")
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company)

    if hasattr(models, "Constraint"):  # Odoo >= 18.1
        _candle_uniq = models.Constraint(
            "UNIQUE (timeframe_id, candle_time)",
            "Satu candle hanya boleh dipindai sekali per timeframe.")
    else:  # Odoo 18.0
        _sql_constraints = [
            ("v_binance_run_candle_uniq", "unique(timeframe_id, candle_time)",
             "Satu candle hanya boleh dipindai sekali per timeframe."),
        ]

    @api.depends("timeframe_code", "candle_time")
    def _compute_name(self):
        for run in self:
            moment = run.candle_time
            run.name = "%s %s" % (
                run.timeframe_code or "", moment.strftime("%Y-%m-%d %H:%M")
                if moment else "")

    @api.depends("scanned", "matched")
    def _compute_match_rate(self):
        for run in self:
            run.match_rate = (100.0 * run.matched / run.scanned) if run.scanned else 0.0

    # ------------------------------------------------------------- helpers
    def _client(self) -> BinanceClient:
        base_url = self.env["ir.config_parameter"].sudo().get_param(
            "v_binance.base_url") or DEFAULT_BASE_URL
        timeout = int(self.env["ir.config_parameter"].sudo().get_param(
            "v_binance.timeout", 20) or 20)
        return BinanceClient(base_url=base_url, timeout=timeout)

    # ---------------------------------------------------------------- scan
    @api.model
    def _scan_timeframe(self, timeframe, force=False, candle_time=None,
                        source=None):
        """Scan satu timeframe. Idempoten terhadap (timeframe, candle)."""
        cfg = timeframe._scanner_config()
        client = self._client()
        # jam server dipakai untuk menentukan candle: jam lokal bisa meleset
        try:
            now_ms = client.server_time_ms()
        except BinanceError as exc:
            _logger.warning("v_binance: jam server tidak tersedia (%s), pakai jam lokal",
                            exc)
            now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        now = datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc)
        candle = candle_time or scanner.last_closed_start(timeframe.code, now)
        candle_naive = candle.astimezone(timezone.utc).replace(tzinfo=None)

        # belum lewat buffer sejak candle close -> tunggu cron berikutnya
        if not force:
            close_at = scanner.next_close(timeframe.code, candle)
            if (now - close_at).total_seconds() < (timeframe.buffer_s or 0):
                return self.browse()

        existing = self.search([
            ("timeframe_id", "=", timeframe.id),
            ("candle_time", "=", candle_naive),
        ], limit=1)
        if existing and existing.state == "done" and not force:
            return existing

        run = existing
        if run:
            run.line_ids.unlink()
            run.write({"state": "running", "log": False, "scanned": 0,
                       "matched": 0, "skipped": 0, "duration": 0.0})
        else:
            run = self.create({
                "timeframe_id": timeframe.id,
                "candle_time": candle_naive,
                "state": "running",
                "source": source or "manual",
            })

        try:
            outcome = scanner.scan(client, cfg, now_ms)
        except BinanceError as exc:
            run.write({"state": "error", "log": "Gagal menghubungi Binance: %s" % exc})
            _logger.warning("v_binance %s: %s", timeframe.code, exc)
            return run
        except Exception as exc:  # noqa: BLE001 - cron tidak boleh mati
            _logger.exception("v_binance %s: error tak terduga", timeframe.code)
            run.write({"state": "error", "log": "Error: %s" % exc})
            return run

        lines = self._create_lines(run, outcome["ok"])
        log_lines = []
        for skipped in outcome["skipped"]:
            log_lines.append("%s: %s" % (skipped["symbol"], skipped.get("note") or "-"))
        log = "\n".join(log_lines)
        run.write({
            "state": "done",
            "scanned": len(outcome["ok"]),
            "matched": len(outcome["matched"]),
            "skipped": len(outcome["skipped"]),
            "duration": outcome["duration"],
            "log": log or "Semua simbol berhasil dipindai.",
            **self._aggregate_values(outcome["ok"]),
        })
        _logger.info("v_binance %s %s: %d simbol, %d sinyal (%.1fs)",
                     timeframe.code, candle_naive, len(lines),
                     len(outcome["matched"]), outcome["duration"])
        return run

    @api.model
    def _aggregate_values(self, rows):
        if not rows:
            return {"avg_macd_pct": 0.0, "avg_adx": 0.0}
        count = float(len(rows))
        return {
            "avg_macd_pct": sum(row.get("macd_pct") or 0.0 for row in rows) / count,
            "avg_adx": sum(row.get("adx") or 0.0 for row in rows) / count,
        }

    def _create_lines(self, run, rows):
        if not rows:
            return self.env["v_binance.line"].browse()
        symbol_model = self.env["v_binance.symbol"]
        symbols = symbol_model._ensure_symbols(
            [row["symbol"] for row in rows],
            prices={row["symbol"]: row.get("close") for row in rows},
            volumes={row["symbol"]: row.get("vol_24h_m") for row in rows})
        ranked = sorted(rows, key=lambda row: row.get("vol_24h_m") or 0.0, reverse=True)
        ranks = {id(row): position + 1 for position, row in enumerate(ranked)}
        values = []
        for row in rows:
            values.append({
                "run_id": run.id,
                "symbol_id": symbols[row["symbol"]].id,
                "close": row.get("close") or 0.0,
                "macd": row.get("macd") or 0.0,
                "macd_pct": row.get("macd_pct") or 0.0,
                "macd_signal": row.get("macd_signal") or 0.0,
                "adx": row.get("adx") or 0.0,
                "plus_di": row.get("plus_di") or 0.0,
                "minus_di": row.get("minus_di") or 0.0,
                "signal_up": row.get("signal_up", False),
                "adx_up": row.get("adx_up", False),
                "macd_ok": row.get("macd_ok", False),
                "adx_ok": row.get("adx_ok", False),
                "matched": row.get("matched", False),
                "vol_24h_m": row.get("vol_24h_m") or 0.0,
                "turnover_m": row.get("turnover_m") or 0.0,
                "bars": row.get("bars") or 0,
                "rank": ranks.get(id(row), 0),
                "macd_prev": row.get("macd_prev") or 0.0,
                "hist": row.get("hist") or 0.0,
                "hist_prev": row.get("hist_prev") or 0.0,
                "adx_prev": row.get("adx_prev") or 0.0,
                "plus_di_prev": row.get("plus_di_prev") or 0.0,
                "minus_di_prev": row.get("minus_di_prev") or 0.0,
                "adx_cross_up_bars": row.get("adx_cross_up_bars", -1),
                "macd_cross_up_bars": row.get("macd_cross_up_bars", -1),
                "macd_cross_down_bars": row.get("macd_cross_down_bars", -1),
            })
        return self.env["v_binance.line"].create(values)

    def action_rescan(self):
        """Ulangi scan untuk candle yang sama (mis. setelah mengubah threshold)."""
        self.ensure_one()
        candle = self.candle_time.replace(tzinfo=timezone.utc)
        run = self._scan_timeframe(self.timeframe_id, force=True,
                                   candle_time=candle, source="manual")
        return {
            "type": "ir.actions.act_window",
            "name": run.name,
            "res_model": "v_binance.run",
            "res_id": run.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_open_lines(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "%s %s" % (self.timeframe_code, self.candle_time),
            "res_model": "v_binance.line",
            "view_mode": "list,form",
            "domain": [("run_id", "=", self.id)],
        }

    # ------------------------------------------------------------ backfill
    @api.model
    def _backfill_timeframe(self, timeframe, count=30, end_date=None):
        """Bangun riwayat N candle terakhir sampai ``end_date`` (inklusif).

        ``end_date`` dihitung dalam UTC: candle dengan open_time >= end_date+1 hari
        dilewati, sehingga data berhenti di hari yang diminta (mis. kemarin).
        """
        cfg = timeframe._scanner_config()
        client = self._client()
        try:
            now_ms = client.server_time_ms()
        except BinanceError:
            now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)

        end_ms = None
        if end_date:
            day = datetime.combine(end_date, datetime.min.time()).replace(
                tzinfo=timezone.utc) + timedelta(days=1)
            end_ms = int(day.timestamp() * 1000)
        snapshots = scanner.backfill(client, cfg, now_ms, int(count), end_ms=end_ms)
        created = 0
        for open_ms in sorted(snapshots):
            candle = datetime.fromtimestamp(open_ms / 1000, timezone.utc)
            candle_naive = candle.replace(tzinfo=None)
            if self.search_count([("timeframe_id", "=", timeframe.id),
                                  ("candle_time", "=", candle_naive)]):
                continue
            rows = snapshots[open_ms]
            values = {
                "timeframe_id": timeframe.id,
                "candle_time": candle_naive,
                "state": "done",
                "source": "backfill",
                "scanned": len(rows),
                "matched": len([row for row in rows if row.get("matched")]),
            }
            values.update(self._aggregate_values(rows))
            run = self.create(values)
            self._create_lines(run, rows)
            created += 1
        return created

    # ---------------------------------------------------------------- cron
    @api.model
    def _cron_dispatch(self):
        """Dipanggil ir.cron tiap menit: jalankan scan untuk TF yang candle-nya tutup."""
        # buang sinyal yang sudah usang sebelum memindai
        try:
            with self.env.cr.savepoint():
                self.env["v_binance.strong"]._expire_stale()
        except Exception:  # noqa: BLE001
            _logger.exception("v_binance: gagal menandai sinyal usang")

        timeframes = self.env["v_binance.timeframe"].search([("active", "=", True)])
        for timeframe in timeframes:
            try:
                with self.env.cr.savepoint():
                    self._scan_timeframe(timeframe, source="cron")
            except Exception:  # noqa: BLE001 - satu TF gagal tidak boleh mematikan yang lain
                _logger.exception("v_binance: cron gagal untuk %s", timeframe.code)

        # sinyal tren kuat (6H/1D/1W harus sepakat)
        try:
            with self.env.cr.savepoint():
                self.env["v_binance.strong"]._run_snapshot()
        except Exception:  # noqa: BLE001
            _logger.exception("v_binance: sinyal kuat gagal")

        # peringkat tren 7 hari sekali per hari (idempoten per tanggal)
        try:
            with self.env.cr.savepoint():
                self.env["v_binance.trend"]._ensure_daily_snapshot()
        except Exception:  # noqa: BLE001
            _logger.exception("v_binance: snapshot tren gagal")


class VBinanceLine(models.Model):
    _name = "v_binance.line"
    _description = "Binance Scan Result"
    _order = "candle_time desc, vol_24h_m desc"

    run_id = fields.Many2one("v_binance.run", string="Scan", required=True,
                             ondelete="cascade", index=True)
    symbol_id = fields.Many2one("v_binance.symbol", string="Simbol",
                                required=True, ondelete="cascade", index=True)
    symbol_label = fields.Char(related="symbol_id.label", store=True, index=True)
    timeframe_id = fields.Many2one(related="run_id.timeframe_id", store=True, index=True)
    timeframe_code = fields.Char(related="run_id.timeframe_id.code", store=True,
                                 index=True)
    candle_time = fields.Datetime(related="run_id.candle_time", store=True, index=True)
    source = fields.Selection(related="run_id.source", store=True)

    close = fields.Float(string="Harga", digits=(16, 8), aggregator="avg")
    macd = fields.Float(string="MACD", digits=(16, 8))
    macd_pct = fields.Float(string="MACD %", digits=(10, 4), aggregator="avg",
                            help="100 * MACD / harga; skala bebas harga. "
                                 "Agregasi rata-rata agar grafik menampilkan nilai asli.")
    macd_signal = fields.Float(string="MACD Signal", digits=(16, 8))
    adx = fields.Float(string="ADX", digits=(8, 4), aggregator="avg")
    plus_di = fields.Float(string="+DI", digits=(8, 4), aggregator="avg")
    minus_di = fields.Float(string="-DI", digits=(8, 4), aggregator="avg")
    signal_up = fields.Boolean(string="Signal Naik")
    adx_up = fields.Boolean(string="ADX Naik")
    macd_ok = fields.Boolean(string="MACD Lolos")
    adx_ok = fields.Boolean(string="ADX Lolos")
    matched = fields.Boolean(string="Sinyal", index=True)
    vol_24h_m = fields.Float(string="Turnover 24 Jam (juta)", digits=(16, 2))
    turnover_m = fields.Float(string="Turnover TF (juta)", digits=(16, 2))
    bars = fields.Integer(string="Bar")

    # nilai bar sebelumnya & crossing, dipakai kriteria sinyal kuat
    macd_prev = fields.Float(string="MACD Sebelum", digits=(16, 8), aggregator="avg")
    hist = fields.Float(string="Histogram", digits=(16, 8), aggregator="avg")
    hist_prev = fields.Float(string="Histogram Sebelum", digits=(16, 8), aggregator="avg")
    adx_prev = fields.Float(string="ADX Sebelum", digits=(8, 4), aggregator="avg")
    plus_di_prev = fields.Float(string="+DI Sebelum", digits=(8, 4), aggregator="avg")
    minus_di_prev = fields.Float(string="-DI Sebelum", digits=(8, 4), aggregator="avg")
    adx_cross_up_bars = fields.Integer(
        string="ADX Tembus 20 (bar lalu)", default=-1,
        help="Berapa bar lalu ADX menembus 20 dari bawah; -1 bila tidak ada.")
    macd_cross_up_bars = fields.Integer(string="MACD Tembus 0 ke Atas (bar lalu)", default=-1)
    macd_cross_down_bars = fields.Integer(string="MACD Tembus 0 ke Bawah (bar lalu)", default=-1)
    strong_up = fields.Boolean(string="Strong Uptrend", compute="_compute_strong", store=True, index=True)
    strong_down = fields.Boolean(string="Strong Downtrend", compute="_compute_strong", store=True, index=True)

    @api.depends("adx", "adx_cross_up_bars", "plus_di", "minus_di",
                 "macd_cross_up_bars", "macd_cross_down_bars", "hist")
    def _compute_strong(self):
        for line in self:
            adx_ok = (line.adx_cross_up_bars >= 0 and (line.adx or 0.0) >= 20.0)
            line.strong_up = bool(
                adx_ok and line.plus_di > line.minus_di
                and line.macd_cross_up_bars >= 0 and (line.hist or 0.0) > 0)
            line.strong_down = bool(
                adx_ok and line.plus_di < line.minus_di
                and line.macd_cross_down_bars >= 0 and (line.hist or 0.0) < 0)
    rank = fields.Integer(
        string="Peringkat", index=True, default=0,
        help="Urutan turnover 24 jam pada scan itu: 1 = terbesar. "
             "Dipakai grafik 'top 5 crypto'.")
