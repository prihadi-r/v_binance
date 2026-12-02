# -*- coding: utf-8 -*-
from odoo import api, fields, models


class VBinanceSymbol(models.Model):
    _name = "v_binance.symbol"
    _description = "Binance Symbol"
    _order = "name"

    name = fields.Char(string="Simbol", required=True, index=True)
    base = fields.Char(string="Base", compute="_compute_parts", store=True)
    quote = fields.Char(string="Quote", compute="_compute_parts", store=True)
    active = fields.Boolean(default=True)
    last_price = fields.Float(string="Harga Terakhir", digits=(16, 8))
    vol_24h_m = fields.Float(string="Turnover 24 Jam (juta)", digits=(16, 2))
    last_seen = fields.Datetime(string="Terlihat Terakhir")
    change_7d_pct = fields.Float(
        string="Perubahan 7 Hari (%)", digits=(10, 4), aggregator="avg",
        help="Diisi saat snapshot tren: kenaikan/penurunan harga 7 hari terakhir.")
    label = fields.Char(string="Label Grafik", compute="_compute_label", store=True,
                        help="Nama simbol + persentase 7 hari, dipakai sebagai label grafik.")
    line_ids = fields.One2many("v_binance.line", "symbol_id", string="Hasil")
    line_count = fields.Integer(compute="_compute_line_count")
    matched_count = fields.Integer(compute="_compute_line_count")

    if hasattr(models, "Constraint"):  # Odoo >= 18.1
        _name_uniq = models.Constraint(
            "UNIQUE (name)", "Simbol Binance harus unik.")
    else:  # Odoo 18.0
        _sql_constraints = [
            ("v_binance_symbol_name_uniq", "unique(name)",
             "Simbol Binance harus unik."),
        ]

    @api.depends("name", "change_7d_pct")
    def _compute_label(self):
        for symbol in self:
            symbol.label = "%s %+.2f%%" % (symbol.name or "", symbol.change_7d_pct or 0.0)

    @api.depends("name")
    def _compute_parts(self):
        for symbol in self:
            name = symbol.name or ""
            if name.endswith("USDT") and len(name) > 4:
                symbol.base = name[:-4]
                symbol.quote = "USDT"
            else:
                symbol.base = name
                symbol.quote = False

    def _compute_line_count(self):
        grouped = self.env["v_binance.line"]._read_group(
            [("symbol_id", "in", self.ids)], ["symbol_id"], ["__count", "matched:sum"])
        counts = {row[0].id: (row[1], row[2] or 0) for row in grouped}
        for symbol in self:
            total, matched = counts.get(symbol.id, (0, 0))
            symbol.line_count = total
            symbol.matched_count = matched

    @api.model
    def _ensure_symbols(self, names, prices=None, volumes=None):
        """Kembalikan ``{nama: record}``, membuat simbol baru bila perlu."""
        names = sorted({name for name in names if name})
        if not names:
            return {}
        records = {symbol.name: symbol for symbol in self.search([("name", "in", names)])}
        for name in names:
            if name not in records:
                records[name] = self.create({"name": name})
        seen = fields.Datetime.now()
        for name in names:
            values = {"last_seen": seen}
            if prices and prices.get(name) is not None:
                values["last_price"] = prices[name]
            if volumes and volumes.get(name) is not None:
                values["vol_24h_m"] = volumes[name]
            records[name].write(values)
        return records
