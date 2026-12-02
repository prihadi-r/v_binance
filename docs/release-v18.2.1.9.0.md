# v18.2.1.9.0 — Tren 7 Hari, label persentase, dan dukungan Odoo 18.2

Rilis ini mengganti grafik indikator yang tidak jelas dengan **peringkat tren 7 hari**,
menambahkan persentase pada nama koin di semua grafik, dan menutup beberapa bug Odoo 18.2
yang membuat dashboard tidak bisa diatur.

## Sorotan

### Peringkat tren 7 hari

- Model baru `v_binance.trend`: snapshot harian berisi **50 koin naik** dan **50 koin turun**,
  diurutkan dari persentase perubahan harga `(close 7 hari lalu → close terakhir)`.
- Universe kandidat: pair USDT dengan turnover 24 jam ≥ **$1 juta** (bisa diubah lewat
  `v_binance.trend_min_turnover`) dan riwayat ≥ 30 candle.
- **Token saham/ETF disaring** memakai tag `bStocks` dari API produk Binance (122 simbol),
  di-cache 7 hari di `ir.config_parameter`. Tanpa ini, daftar dipenuhi NVDAB/SOXLB/KORUB.
- Dashboard: dua grafik batang Top 10 dan dua tabel peringkat lengkap, berdampingan.

### Persentase pada nama koin

- `v_binance.symbol.change_7d_pct` + `symbol.label` → `EULUSDT +63.10%`.
- Dipakai di grafik tren (sumbu X), grafik sinyal, legenda MACD, dan pivot nilai.

### Indikator per koin, bukan rata-rata

- MACD % dan DMI ditampilkan **satu garis per koin** (bukan agregat seluruh universe).
- Measure `macd_pct`, `adx`, `+DI`, `−DI`, `close` memakai agregasi **avg**, sehingga angka
  yang tampil adalah nilai indikator asli.
- Grafik dikelompokkan **per hari** dan tidak di-*stack* — dua kesalahan yang membuat nilai
  ADX tampil ribuan pada rilis sebelumnya.

### Presisi 4 desimal seperti TradingView

- `adx`, `plus_di`, `minus_di` kini `digits=(8, 4)`.
- Diverifikasi terhadap grafik TradingView ZECUSDT 1D (1 Des 2026):
  `ADX 29.6429`, `+DI 18.1623`, `−DI 22.4259`, `MACD −88.11`, `signal −103.11`, `hist +15.01`
  — cocok sampai desimal terakhir.

## Kompatibilitas Odoo 18.2

- Versi manifest `18.2.x` (Odoo menolak modul dengan prefix serie berbeda).
- Constraint unik memakai `models.Constraint` (API ≥ 18.1) dengan fallback `_sql_constraints`
  untuk 18.0 — sejak 18.1 atribut lama diabaikan, sehingga `unique(timeframe_id, candle_time)`
  tidak akan terbentuk tanpa perubahan ini.

## Perbaikan dashboard

- **Change Layout gagal** (`edit_custom() missing custom_id`): dashboard kini dibuatkan
  custom view per user saat modul dimuat.
- **Dashboard error setelah layout disimpan** (`Name 'null' is not defined`): setiap `<action>`
  membawa `context="{}"` eksplisit, sehingga board tidak menulis `context="null"`.
- Kolom persentase dipindah ke depan agar tidak terpotong pada widget sempit.

## Operasional

- Cron pemindaian **15 menit** (sebelumnya 1 menit), tetap idempoten.
- Wizard Backfill punya field **"Data sampai tanggal"** (default kemarin), sehingga deret waktu
  bisa berhenti di hari tertentu.
- Dua list peringkat + dua grafik tren disusun eksplisit per kolom, bukan selang-seling.

## Pengujian

29 test otomatis tanpa jaringan: indikator (7), scanner & kalender (10), alur simpan scan (7),
peringkat tren (5).

## Dokumentasi & lisensi

- **LICENSE** ditambahkan: GNU LGPL-3.0, terdeteksi GitHub sebagai `LGPL-3.0`.
- README diperbarui: screenshot dashboard terbaru (tren + peringkat + label persen), bagian
  peringkat tren 7 hari, tabel verifikasi TradingView, dan konfigurasi `trend_*`.

## Instalasi

```bash
cp -r v_binance /path/ke/addons/
sudo chown -R odoo:odoo /path/ke/addons/v_binance
sudo -u odoo /usr/bin/odoo -c /etc/odoo/odoo.conf -d NAMA_DB -i v_binance --stop-after-init
sudo systemctl restart odoo
```

Atau `./install_v_binance.sh NAMA_DB`. Setelah terpasang, jalankan **Backfill** agar grafik terisi.

> Untuk Odoo 18.0, ubah prefix versi di `__manifest__.py` menjadi `18.0.1.9.0`.

**Changelog penuh:** bandingkan `v18.0.1.0.0...v18.2.1.9.0`
