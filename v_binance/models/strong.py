# -*- coding: utf-8 -*-
"""Sinyal tren kuat: 5 strong uptrend dan 5 strong downtrend.

Sebuah koin dianggap layak hanya bila **6H, 1D, dan 1W** berada pada kondisi
yang sama (konfluensi):

* ADX menembus 20 dari bawah lalu naik (dalam ``cross_lookback`` bar)
* +DI di atas -DI (uptrend) atau di bawah -DI (downtrend)
* garis MACD menembus 0 (ke atas / ke bawah) dalam ``cross_lookback`` bar
* histogram MACD hijau (uptrend) atau merah (downtrend)

Peringkat memakai jumlah timeframe yang cocok, lalu ADX 1D tertinggi.
"""
import logging
from datetime import timedelta

from odoo import api, fields, models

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

    @api.depends("symbol_id", "direction", "adx")
    def _compute_name(self):
        for row in self:
            row.name = "%s %s (ADX %.2f)" % (
                row.symbol_id.name or "",
                "UP" if row.direction == "up" else "DOWN",
                row.adx or 0.0)

    # ------------------------------------------------------------- snapshot
    @api.model
    def _config(self):
        params = self.env["ir.config_parameter"].sudo()
        return {
            # minimal berapa TF yang harus memenuhi kriteria penuh (1..3).
            # 3 = konfluensi ketat; 1 = tampilkan kandidat terdekat.
            "required": int(params.get_param("v_binance.strong_required_tf", 1) or 1),
            "top": int(params.get_param("v_binance.strong_top", 5) or 5),
        }

    @api.model
    def _latest_lines(self):
        """{timeframe_code: {symbol_id: line}} untuk run terakhir tiap TF."""
        Line = self.env["v_binance.line"]
        data = {}
        for code in REQUIRED_TIMEFRAMES:
            run = self.env["v_binance.run"].search(
                [("timeframe_code", "=", code), ("state", "=", "done")],
                order="candle_time desc", limit=1)
            if not run:
                continue
            data[code] = {line.symbol_id.id: line for line in run.line_ids}
        return data

    @api.model
    def _run_snapshot(self):
        cfg = self._config()
        per_tf = self._latest_lines()
        codes = [c for c in REQUIRED_TIMEFRAMES if c in per_tf]
        if len(codes) < len(REQUIRED_TIMEFRAMES):
            _logger.warning("v_binance strong: data TF belum lengkap (%s)", codes)
            return 0

        symbols = set(per_tf[codes[0]])
        for code in codes[1:]:
            symbols &= set(per_tf[code])
        if not symbols:
            return 0

        date = max((per_tf[c][s].candle_time.date() for c in codes for s in symbols
                    if per_tf[c].get(s)), default=None)
        def _score(line, direction):
            if not line:
                return 0
            points = 0
            points += 1 if line.adx_cross_up_bars >= 0 and (line.adx or 0) >= 20 else 0
            if direction == "up":
                points += 1 if line.plus_di > line.minus_di else 0
                points += 1 if line.macd_cross_up_bars >= 0 else 0
                points += 1 if (line.hist or 0) > 0 else 0
            else:
                points += 1 if line.plus_di < line.minus_di else 0
                points += 1 if line.macd_cross_down_bars >= 0 else 0
                points += 1 if (line.hist or 0) < 0 else 0
            return points

        candidates = {"up": [], "down": []}
        for symbol_id in symbols:
            flags = {c: per_tf[c][symbol_id] for c in codes}
            up = sum(1 for line in flags.values() if line.strong_up)
            down = sum(1 for line in flags.values() if line.strong_down)
            detail = " ".join(
                "%s:%s" % (c, "up" if flags[c].strong_up else
                           ("down" if flags[c].strong_down else "-"))
                for c in codes)
            base = flags["1D"]
            for direction, count in (("up", up), ("down", down)):
                score = sum(_score(line, direction) for line in flags.values())
                if count < cfg["required"]:
                    continue
                candidates[direction].append({
                    "symbol_id": symbol_id,
                    "direction": direction,
                    "match_count": count,
                    "score": score,
                    "detail": detail,
                    "adx": base.adx,
                    "plus_di": base.plus_di,
                    "minus_di": base.minus_di,
                    "macd": base.macd,
                    "hist": base.hist,
                })

        self.search([("is_latest", "=", True)]).write({"is_latest": False})
        self.search([("date", "=", date)]).unlink()

        values = []
        for direction in ("up", "down"):
            rows = sorted(candidates[direction],
                          key=lambda r: (r["match_count"], r["score"], r["adx"] or 0.0),
                          reverse=True)[:cfg["top"]]
            for position, row in enumerate(rows, start=1):
                values.append(dict(row, date=date, rank=position, is_latest=True))
        if values:
            self.create(values)
        _logger.info("v_binance strong %s: %d simbol, %d up, %d down", date,
                     len(symbols), len(candidates["up"]), len(candidates["down"]))
        return len(values)

    @api.model
    def action_run_snapshot(self):
        return {"created": self._run_snapshot()}
