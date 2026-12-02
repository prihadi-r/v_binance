# v18.2.1.0.0 — dukungan Odoo 18.2

Rilis ini menyesuaikan modul dengan Odoo **18.2** (serie `18.2.x`). Isi fitur sama
dengan `v18.0.1.0.0`; yang berubah hanya kompatibilitas API.

## Perbaikan

- **Versi manifest** `18.0.1.0.0` → `18.2.1.0.0`. Odoo menolak modul yang prefix versinya
  tidak sama dengan serie server (`check_version` di `odoo/modules/module.py`); gejalanya
  modul muncul sebagai *uninstallable* tanpa pesan sebab yang jelas.
- **Constraint unik** memakai `models.Constraint` (API sejak 18.1) dengan fallback
  `_sql_constraints` untuk 18.0. Di 18.2, `_sql_constraints` **diabaikan** — kalau
  dibiarkan, `unique(timeframe_id, candle_time)` tidak dibuat dan cron bisa menyimpan
  candle yang sama dua kali.

## Yang tidak berubah

`_read_group`, `aggregator`, `ir.cron` (delegasi ke `ir.actions.server`), `<list>`,
`<graph>`, `<pivot>`, dan dashboard `board` masih kompatibel di 18.2 — diuji langsung
pada instance 18.2: install bersih, backfill 60 run / 810 baris, dan cron menghasilkan
scan otomatis (19 simbol, 3 sinyal, 2,65 detik).

## Instalasi

```bash
cp -r v_binance /path/ke/addons/
sudo chown -R odoo:odoo /path/ke/addons/v_binance
sudo -u odoo /usr/bin/odoo -c /etc/odoo/odoo.conf -d NAMA_DB -i v_binance --stop-after-init
sudo systemctl restart odoo
```

Untuk Odoo 18.0, ubah prefix versi di `__manifest__.py` menjadi `18.0.1.0.0`.
