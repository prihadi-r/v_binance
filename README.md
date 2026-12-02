<!--
README ini mengikuti panduan GitHub:
https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-readmes
Struktur: judul → badge → deskripsi singkat → gambar → daftar isi → isi → lisensi.
-->

# Binance Multi-Timeframe Scanner untuk Odoo

[![Release](https://img.shields.io/github/v/release/prihadi-r/v_binance?sort=semver)](https://github.com/prihadi-r/v_binance/releases)
[![Odoo](https://img.shields.io/badge/Odoo-18.2-875A7B?logo=odoo&logoColor=white)](https://www.odoo.com)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-15-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org)
[![License](https://img.shields.io/badge/License-LGPL--3-blue.svg)](LICENSE)
[![Tests](https://img.shields.io/badge/tests-29%20passed-brightgreen)](#pengujian)
[![Indicators](https://img.shields.io/badge/indikator-MACD%20%2B%20DMI-informational)](#indikator)
[![Trend](https://img.shields.io/badge/tren-50%20naik%20%2F%2050%20turun-important)](#peringkat-tren-7-hari)

Pemindai pasar Binance untuk timeframe **6H, 1D, 1W, 1M** yang menyimpan hasilnya di Odoo 18,
menampilkannya sebagai dashboard, dan memberi **peringkat tren 7 hari** — 50 koin naik dan
50 koin turun, diurutkan dari persentase perubahan harga.

![Dashboard Binance di Odoo](screenshots/dashboard.png)

---

## Daftar isi

- [Latar belakang](#latar-belakang)
- [Fitur](#fitur)
- [Indikator](#indikator)
- [Timeframe](#timeframe)
- [Peringkat tren 7 hari](#peringkat-tren-7-hari)
- [Arsitektur](#arsitektur)
- [Struktur repositori](#struktur-repositori)
- [Instalasi](#instalasi)
- [Pemakaian](#pemakaian)
- [Konfigurasi](#konfigurasi)
- [Pengujian](#pengujian)
- [Verifikasi terhadap TradingView](#verifikasi-terhadap-tradingview)
- [Review skrip asli](#review-skrip-asli)
- [Batasan](#batasan)
- [Kontribusi](#kontribusi)
- [Lisensi](#lisensi)
- [Topik repositori](#topik-repositori)

---

## Latar belakang

Skrip awal (`binance_original.py`) adalah scanner 15 menit yang mencetak hasil ke terminal.
Saat dipakai untuk timeframe besar, empat hal membuat hasilnya tidak bisa dipercaya:

| Masalah | Dampak pada 6H/1D/1W/1M |
|---|---|
| Candle terakhir belum close ikut dihitung | 1W/1M repaint sepanjang minggu/bulan |
| Ambang MACD absolut `[-100, +100]` | BTC/ETH selalu ditolak, alt murah selalu lolos |
| Gate ADX `≤ 20` untuk semua TF | 1M praktis tidak pernah menghasilkan kandidat |
| Penjadwalan modulo 15 menit | 1W jalan hari Kamis, 1M bergeser tiap bulan |

Analisis lengkap beserta angka pengukurannya ada di [`REVIEW.md`](REVIEW.md).

## Fitur

- **Hanya candle closed** — candle yang masih berjalan dibuang sebelum indikator dihitung,
  jadi sinyal final dan bisa direproduksi.
- **MACD ternormalisasi** — `100 × MACD / harga`, dengan ambang per timeframe.
- **DMI per koin** — `+DI`, `−DI`, dan `ADX` disimpan 4 desimal, sama dengan tampilan TradingView.
- **Agregasi rata-rata** — measure grafik memakai `avg`, bukan penjumlahan, sehingga angka yang
  tampil adalah nilai indikator asli.
- **Peringkat tren 7 hari** — 50 naik + 50 turun, dengan filter koin likuid dan pembuangan
  token saham/ETF.
- **Persentase pada nama koin** di semua grafik (`EULUSDT +63.10%`), bukan hanya di tooltip.
- **Dashboard 6 widget**: dua grafik tren, dua tabel peringkat, MACD Top 5, dan riwayat scan.
- **Dashboard Sinyal Kuat**: 5 uptrend + 5 downtrend dari aturan ADX/DI/MACD/histogram,
  dengan tiga tingkat ketat (`entry`, `trend`, `loose`) yang bisa dipilih lewat parameter.
- **Cron 15 menit** yang idempoten; satu candle hanya dipindai sekali per timeframe.
- **Backfill sampai tanggal tertentu** (default kemarin) untuk mengisi deret waktu.
- **Tanpa dependensi tambahan** — indikator ditulis murni Python; tidak butuh pandas/numpy.
- **29 test otomatis** yang berjalan tanpa jaringan.

## Indikator

| Indikator | Parameter | Catatan |
|---|---|---|
| MACD | 12 / 26 / 9 | EMA `adjust=False`, nilai pertama sebagai seed |
| DMI / ADX | 14 | Wilder's RMA dengan seed SMA (bukan `ewm` biasa) |
| MACD % | — | `100 × MACD / close`, dipakai sebagai ambang dan measure grafik |

Implementasi di [`models/indicators.py`](v_binance/models/indicators.py). Nilai `adx`, `plus_di`,
`minus_di` disimpan dengan `digits=(8, 4)`.

## Timeframe

| TF | Interval | Limit | `min_bars` | `\|MACD%\|` maks | Band ADX | Slope |
|----|----------|-------|------------|------------------|----------|-------|
| 6H | `6h` | 1000 | 300 | 3.0 | 0–25 | 1 bar |
| 1D | `1d` | 1000 | 300 | 7.0 | 0–25 | 1 bar |
| 1W | `1w` | 1000 | 200 | 18.0 | 0–25 | 1 bar |
| 1M | `1M` | 1000 | 100 | 35.0 | mati | 2 bar |

> `1M` (huruf besar) = bulan, `1m` = menit. Salah huruf akan menarik candle menit tanpa error.

![Konfigurasi timeframe](screenshots/timeframe.png)

## Peringkat tren 7 hari

Setiap hari modul membuat snapshot peringkat:

```
perubahan (%) = (close terakhir / close 7 candle harian sebelumnya − 1) × 100
```

- **Kandidat**: pair USDT dengan turnover 24 jam ≥ `$1.000.000` (bisa diubah) dan riwayat
  ≥ 30 candle harian.
- **Token saham/ETF dibuang** memakai tag `bStocks` dari API produk Binance (122 simbol),
  di-cache 7 hari di `ir.config_parameter`. Tanpa filter ini daftar dipenuhi NVDAB/SOXLB/KORUB.
- **50 teratas** disimpan sebagai `side = gainer`, **50 terbawah** sebagai `side = loser`,
  masing-masing dengan `rank` 1…50.
- Baris terbaru ditandai `is_latest`, sehingga dashboard cukup memfilter satu tanggal.

![Peringkat tren 7 hari](screenshots/tren-7-hari.png)

## Arsitektur

```mermaid
flowchart LR
    A["ir.cron tiap 15 menit"] --> B{candle baru close?}
    B -- belum --> A
    B -- ya --> C["GET /api/v3/klines"]
    C --> D[buang candle belum close]
    D --> E[MACD + DMI/ADX]
    E --> F[("v_binance.run + line")]
    A --> G[snapshot tren 7 hari]
    G --> H[("v_binance.trend")]
    F --> I[Dashboard / Graph / Pivot]
    H --> I
```

```mermaid
erDiagram
    v_binance_timeframe ||--o{ v_binance_run : "timeframe_id"
    v_binance_run       ||--o{ v_binance_line : "run_id"
    v_binance_symbol    ||--o{ v_binance_line : "symbol_id"
    v_binance_symbol    ||--o{ v_binance_trend : "symbol_id"
```

Lapisan scanner (`binance_client.py`, `indicators.py`, `scanner.py`) tidak mengimpor Odoo,
sehingga bisa diuji tanpa database. Lapisan ORM hanya menyimpan hasil.

## Struktur repositori

```
.
├── v_binance/                  # modul Odoo 18
│   ├── models/                 # client, indikator, scanner, ORM, dashboard, board_patch
│   ├── views/                  # list, form, graph, pivot, search, menu
│   ├── data/                   # 4 timeframe default + ir.cron 15 menit
│   ├── security/               # grup User/Manager + ACL
│   ├── migrations/             # pembersihan record usang saat upgrade
│   ├── wizard/                 # backfill (dengan batas tanggal)
│   ├── tests/                  # 29 test tanpa jaringan
│   └── README.md               # dokumentasi modul
├── screenshots/                # tangkapan layar dashboard, tren, sinyal, timeframe
├── docs/                       # catatan rilis per versi
├── binance_original.py         # skrip asli (bahan review)
├── binance_mtf.py              # perbaikan 6H/1D/1W/1M versi CLI
├── REVIEW.md                   # review teknis + angka pengukuran
└── install_v_binance.sh        # pasang/upgrade di instance systemd
```

## Instalasi

Prasyarat: Odoo 18 dan modul `board` (ikut terpasang sebagai dependensi). Tidak perlu API key —
Binance market data bersifat publik.

> **Versi modul harus sama dengan serie server.** Odoo menolak modul yang prefix versinya
> berbeda: `18.0.x` hanya untuk 18.0, `18.2.x` hanya untuk 18.2. Kalau modul muncul sebagai
> *uninstallable*, hampir selalu ini sebabnya. Ubah angka `18.x` pertama di
> `v_binance/__manifest__.py` sesuai `odoo-bin --version`.

```bash
# 1. salin modul ke salah satu direktori di addons_path
cp -r v_binance /path/ke/addons/

# 2. kepemilikan dan izin
sudo chown -R odoo:odoo /path/ke/addons/v_binance
sudo find /path/ke/addons/v_binance -type d -exec chmod 755 {} \;
sudo find /path/ke/addons/v_binance -type f -exec chmod 644 {} \;

# 3. pasang lewat CLI
sudo systemctl stop odoo
sudo -u odoo /usr/bin/odoo -c /etc/odoo/odoo.conf -d NAMA_DB -i v_binance --stop-after-init
sudo systemctl start odoo
```

Atau `./install_v_binance.sh NAMA_DB` (deteksi service/config/addons_path otomatis;
`--dry-run` untuk melihat rencananya). Setelah terpasang, jalankan **Backfill** agar grafik terisi.

## Pemakaian

| Menu | Fungsi |
|------|--------|
| **Dashboard** | Tren Naik (Top 10), Tren Turun (Top 10), Peringkat 50 Naik, Peringkat 50 Turun, MACD % Top 5 (1D), Scan Terakhir |
| **Sinyal** | Daftar `matched`, bisa dialihkan ke graph/pivot/list |
| **Analisis** | MACD % Top 5, Tren 7 Hari Naik/Turun, Peringkat Tren, Nilai MACD % per Simbol |
| **Scan** | Riwayat per candle, sumber (cron/manual/backfill), tombol **Scan Ulang** |
| **Simbol** | Master simbol, harga terakhir, perubahan 7 hari, jumlah sinyal |
| **Konfigurasi ▸ Timeframe** | Ambang per TF, **Scan Sekarang**, **Backfill** |

![Dashboard Sinyal Kuat](screenshots/sinyal-kuat.png)

![Sinyal per simbol](screenshots/sinyal.png)

Alur singkat:

1. Buka **Binance ▸ Konfigurasi ▸ Timeframe**, periksa ambang tiap TF.
2. Klik **Backfill**, isi jumlah candle dan **data sampai tanggal** (default kemarin).
3. Cron berjalan tiap 15 menit; hanya candle yang sudah close yang ditambahkan.
4. Ubah ambang kapan saja, lalu **Scan Ulang** pada candle terakhir untuk melihat efeknya.

## Konfigurasi

| Key | Default | Keterangan |
|-----|---------|------------|
| `v_binance.base_url` | `https://data-api.binance.vision` | Ganti bila memakai mirror/proxy |
| `v_binance.timeout` | `20` | Timeout HTTP (detik) |
| `v_binance.trend_min_turnover` | `1000000` | Turnover 24 jam minimum agar koin masuk peringkat tren |
| `v_binance.trend_top` | `50` | Jumlah koin per sisi (naik & turun) |
| `v_binance.stock_bases` | (cache) | Daftar token saham/ETF dari tag `bStocks`, diperbarui tiap 7 hari |
| `v_binance.strong_mode` | `entry` | `entry` (1D penuh + 6H/1W searah), `trend`, atau `loose` |
| `v_binance.strong_universe` | `200` | Jumlah koin yang dipindai untuk sinyal kuat |
| `v_binance.strong_min_turnover` | `1000000` | Turnover 24 jam minimum kandidat sinyal kuat |

Parameter timeframe (ambang, `min_bars`, jumlah simbol, buffer) ada di record
`v_binance.timeframe` dan bisa diedit langsung di list view.

## Pengujian

```bash
odoo -d NAMA_DB -i v_binance --test-enable --test-tags /v_binance --stop-after-init
```

**29 test** tanpa jaringan: nilai karakterisasi EMA/RMA/MACD/DMI, sifat arah DMI, batas kalender
candle (termasuk pergantian tahun), filter universe, aturan `matched`, alur simpan scan,
idempotensi, backfill, penyusunan dashboard, dan peringkat tren (termasuk pembuangan token saham).

Skrip CLI bisa diuji tanpa Odoo:

```bash
python3 binance_mtf.py 6h
```

## Verifikasi terhadap TradingView

Nilai indikator modul dibandingkan dengan grafik TradingView **ZECUSDT 1D** pada candle
1 Desember 2026:

| Metrik | Modul | TradingView |
|---|---|---|
| Close | 826.75 | 826.75 |
| MACD | −88.1081 | −88.11 |
| Signal | −103.1138 | −103.11 |
| Histogram | +15.0057 | +15.01 |
| ADX | 29.6429 | 29.6429 |
| +DI | 18.1623 | 18.1623 |
| −DI | 22.4259 | 22.4259 |

## Review skrip asli

[`REVIEW.md`](REVIEW.md) memuat 4 temuan P0 dan 7 temuan P1 beserta angka hasil pengukuran
langsung ke `data-api.binance.vision`:

- repaint candle berjalan (terverifikasi pada 6H: 2 dari 20 simbol berubah status),
- MACD absolut vs skala harga (BTC 1D `MACD = −3 830`, DOGE 1D `= −0.0034`),
- gate ADX `≤ 20` hanya 6,5% bar di 1M,
- penjadwalan modulo yang salah 3 hari untuk 1W dan tidak mungkin untuk 1M.

## Batasan

- **1M tipis**: dari 40 simbol teratas hanya ~7 yang punya ≥ 100 candle bulanan, sehingga
  timeframe 1M wajar menghasilkan sedikit baris.
- **Bukan sinyal trading**: filter ini menandai "regime tanpa tren yang baru berbalik"
  (pre-breakout). Sampel per aset hanya ~100 pada 1D/1W/1M, jadi belum bisa divalidasi
  statistik tanpa backtest pada candle closed.
- **Cron inline** di worker Odoo: ±3–5 detik per timeframe untuk 20–40 simbol, dan snapshot
  tren ±15 detik untuk ~150 kandidat.
- **Cron bisa dipause** bila data harus berhenti di tanggal tertentu (mis. untuk analisis
  historis); lihat **Settings ▸ Technical ▸ Scheduled Actions**.
- **Tanpa multi-company rule** — data bersifat global untuk satu database.

## Kontribusi

1. Fork, buat branch (`feat/nama-fitur`).
2. Jalankan test: `--test-tags /v_binance` harus tetap 0 gagal.
3. Untuk perubahan model, sertakan `-u v_binance` + restart di langkah verifikasi.
4. Buka pull request dengan deskripsi perubahan dan tangkapan layar bila mengubah tampilan.

## Lisensi

Dirilis di bawah [GNU LGPL-3.0](LICENSE) — teks lengkap ada di [`LICENSE`](LICENSE).
`binance_original.py` disertakan sebagai bahan review dan hak cipta tetap pada penulis aslinya.

## Topik repositori

`odoo` · `odoo18` · `odoo-addon` · `binance` · `cryptocurrency` · `technical-analysis` ·
`macd` · `adx` · `dmi` · `trading-scanner` · `market-data` · `python` · `dashboard` ·
`crypto-scanner`

Untuk merilis versi baru, gunakan tag yang mengikuti versi modul:

```bash
git tag -a v18.2.1.9.0 -m "v_binance 18.2.1.9.0"
git push origin v18.2.1.9.0
```
