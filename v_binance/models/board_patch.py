# -*- coding: utf-8 -*-
"""Perbaikan kecil untuk dashboard ``board.board``.

Di Odoo 18.2, ``board.board.get_view`` tidak menyertakan kunci
``custom_view_id`` bila pengguna belum pernah menyimpan layout. Akibatnya
``BoardController.saveBoard()`` mengirim RPC tanpa ``custom_id`` dan server
melempar:

    TypeError: View.edit_custom() missing 1 required positional argument: 'custom_id'

Menambahkan kunci tersebut dengan nilai ``False`` membuat RPC mengirim
``custom_id: false`` sehingga Odoo membuat custom view baru (bukan gagal).
"""
from odoo import api, models


class Board(models.AbstractModel):
    _inherit = "board.board"

    @api.model
    def get_view(self, view_id=None, view_type="form", **options):
        result = super().get_view(view_id=view_id, view_type=view_type, **options)
        result.setdefault("custom_view_id", False)
        return result
