# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models


class VBinanceBackfillWizard(models.TransientModel):
    _name = "v_binance.backfill.wizard"
    _description = "Backfill Riwayat Scan Binance"

    timeframe_ids = fields.Many2many(
        "v_binance.timeframe", string="Timeframe", required=True,
        default=lambda self: self.env["v_binance.timeframe"].search(
            [("active", "=", True)]).ids)
    count = fields.Integer(
        string="Jumlah Candle", default=30, required=True,
        help="Hitung ulang kondisi untuk N candle terakhir yang sudah close, "
             "supaya grafik langsung punya deret waktu.")
    end_date = fields.Date(
        string="Data sampai tanggal", required=True,
        default=lambda self: fields.Date.context_today(self) - timedelta(days=1),
        help="Candle dengan tanggal setelah ini dilewati. Default kemarin, "
             "supaya candle berjalan hari ini tidak ikut.")
    note = fields.Text(
        string="Catatan", compute="_compute_note",
        default="Backfill memakai satu permintaan klines per simbol per timeframe; "
                "hasilnya ditandai sumber 'Backfill' dan tidak menimpa scan nyata.")

    @api.depends("count", "timeframe_ids", "end_date")
    def _compute_note(self):
        for wizard in self:
            wizard.note = (
                "Akan menghitung ulang %d candle terakhir sampai %s untuk %s. "
                "Candle yang sudah punya hasil akan dilewati."
                % (wizard.count,
                   wizard.end_date.strftime("%d %b %Y") if wizard.end_date else "-",
                   ", ".join(wizard.timeframe_ids.mapped("code")) or "-"))

    def action_run(self):
        self.ensure_one()
        run_model = self.env["v_binance.run"]
        created = 0
        for timeframe in self.timeframe_ids:
            created += run_model._backfill_timeframe(timeframe, self.count,
                                                     end_date=self.end_date)
        return {
            "type": "ir.actions.act_window",
            "name": "Hasil Backfill",
            "res_model": "v_binance.run",
            "view_mode": "list,graph",
            "domain": [("timeframe_id", "in", self.timeframe_ids.ids),
                       ("source", "=", "backfill")],
            "context": {"search_default_group_timeframe": 1},
            "target": "current",
            "help": "%d scan dibuat oleh backfill." % created,
        }
