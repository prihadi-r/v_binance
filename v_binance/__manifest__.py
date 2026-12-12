# -*- coding: utf-8 -*-
{
    "name": "Binance Multi-Timeframe Scanner",
    # Versi = serie server + versi aplikasi, maksimal tiga angka setelah serie.
    # Odoo 18.2 menolak manifest yang serie-nya berbeda (mis. 18.3.x) dengan
    # "invalid manifest", sehingga modul tidak pernah dimuat. Server lokal
    # melaporkan 18.2alpha1, jadi versi ini harus 18.2.x.
    "version": "18.2.10.2.0",
    "summary": "Pemindai MACD + DMI/ADX Binance untuk 6H, 1D, 1W dan 1M, "
               "lengkap dengan grafik dan dashboard",
    "description": """
Binance Multi-Timeframe Scanner
===============================

Memindai pasangan USDT teratas di Binance pada timeframe 6H, 1D, 1W dan 1M,
lalu menyimpan hasilnya agar bisa ditampilkan sebagai grafik di dashboard Odoo.

Fitur
-----

- Hanya memakai candle yang sudah close, jadi tidak ada repaint.
- MACD dinormalisasi menjadi persen harga, sehingga ambangnya berlaku lintas
  aset dan lintas timeframe.
- Ambang, universe, dan warm-up per timeframe bisa diatur dari UI.
- Hasil disimpan per candle dan per simbol, siap diagregasi dengan graph dan
  pivot bawaan Odoo.
- Cron tiap menit mengecek timeframe yang candle-nya baru tutup.
- Backfill N candle terakhir untuk langsung mengisi deret waktu grafik.
""",
    "author": "v.binance",
    "website": "https://binance.com",
    "category": "Productivity",
    "license": "LGPL-3",
    "depends": ["base", "web", "board"],
    "data": [
        "security/v_binance_security.xml",
        "security/ir.model.access.csv",
        "data/v_binance_timeframe_data.xml",
        "data/v_binance_cron.xml",
        "views/v_binance_timeframe_views.xml",
        "views/v_binance_symbol_views.xml",
        "views/v_binance_run_views.xml",
        "views/v_binance_line_views.xml",
        "views/v_binance_trend_views.xml",
        "views/v_binance_fast_views.xml",
        "views/v_binance_strong_views.xml",
        "views/v_binance_dashboard_views.xml",
        "views/v_binance_menus.xml",
        "wizard/v_binance_backfill_views.xml",
        "views/v_binance_settings_page_views.xml",
        "views/v_binance_settings_views.xml",
    ],
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": True,
}
