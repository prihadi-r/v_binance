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
[![Tests](https://img.shields.io/badge/tests-48-brightgreen)](#pengujian)
[![Sinyal](https://img.shields.io/badge/sinyal-15M%20%2B%201D%2F4H-blueviolet)](#fitur)
[![Telegram](https://img.shields.io/badge/notifikasi-Telegram-26A5E4?logo=telegram&logoColor=white)](#notifikasi-telegram)
[![Indicators](https://img.shields.io/badge/indikator-MACD%20%2B%20DMI-informational)](#indikator)
[![Trend](https://img.shields.io/badge/tren-50%20naik%20%2F%2050%20turun-important)](#peringkat-tren-7-hari)

Pemindai pasar Binance untuk timeframe **15M, 6H, 1D, 1W, 1M** yang menyimpan hasilnya di
Odoo 18, menampilkannya sebagai dashboard, dan memberi **peringkat tren 7 hari** — 50 koin
naik dan 50 koin turun, diurutkan dari persentase perubahan harga.

> **Rilis terbaru:** [v18.2.10.3.0 — Sinyal kuat 1D + konfirmasi 4H](https://github.com/prihadi-r/v_binance/releases/tag/v18.2.10.3.0)

![Dashboard Binance di Odoo](screenshots/dashboard.png)

---

## Daftar isi

- [Latar belakang](#latar-belakang)
- [Fitur](#fitur)
- [Indikator](#indikator)
- [Timeframe](#timeframe)
- [Peringkat tren 7 hari](#peringkat-tren-7-hari)
- [Sinyal kuat 1D + 4H](#sinyal-kuat-1d--4h)
- [Dashboard 15M](#dashboard-15m)
- [Notifikasi Telegram](#notifikasi-telegram)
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
- **Dashboard Sinyal Kuat**: 5 uptrend + 5 downtrend dari **sinyal kuat 1D** —
  **3 candle harian searah** (`G,G,G` / `R,R,R`) yang dikonfirmasi **4H**
  (mode lama: konfluensi 6H/1D/1W).
- **Dashboard 15M**: 5 bullish + 5 bearish dari candle 15M terakhir; candle pemicu harus
  searah (hijau/merah), dan snapshot diganti begitu candle baru close.
- **Aset perpetual**: universe menggabungkan spot dan futures (522 kontrak USDT); bearish
  hanya untuk koin yang punya pasar perpetual.
- **Bukan aset dipatok**: stablecoin dan pasangan dengan rentang 24 jam < 0,1% (mis.
  `RWUSDUSDT`) tidak masuk universe, karena ADX/DI-nya hanya derau.
- **Notifikasi Telegram**: satu pesan berisi kelompok BULLISH dan BEARISH, tiap kelompok
  diurutkan menurut persentase perubahan candle.
- **Kedaluwarsa sinyal**: sinyal kuat gugur setelah 12 jam (basis candle 4H); sinyal 15M
  dikosongkan pada candle baru yang tidak memenuhi aturan (60 menit hanya pengaman bila
  cron berhenti).
- **Cron 15 menit** yang idempoten; satu candle hanya dipindai sekali per timeframe.
- **Backfill sampai tanggal tertentu** (default kemarin) untuk mengisi deret waktu.
- **Tanpa dependensi tambahan** — indikator ditulis murni Python; tidak butuh pandas/numpy.
- **48 test otomatis** yang berjalan tanpa jaringan (5 di antaranya untuk aturan 1D+4H).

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
> Timeframe **4H** tidak perlu record sendiri — dipakai langsung oleh pemindai sinyal kuat 1D.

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

## Sinyal kuat 1D + 4H

Aturan bawaan (`v_binance.strong_mode = 1d4h`) adalah **sinyal kuat 1D**:
tiga candle harian searah, dikonfirmasi timeframe 4H.

| Syarat | Uptrend | Downtrend |
|---|---|---|
| 3 candle harian | **`G,G,G`** (3 hari hijau) | **`R,R,R`** (3 hari merah) |
| DI 4H | `+DI > −DI` | `+DI < −DI` |
| MACD 4H | histogram > 0 | histogram < 0 |
| Pasar | spot atau perpetual | **hanya perpetual** |
| Peringkat | ADX 4H tertinggi | sama |
| Masa berlaku | 12 jam (`strong_max_age_hours`) | sama |

ADX/DI/histogram **1D** hanya ditampilkan sebagai kolom opsional, bukan syarat.
Mode lama berbasis konfluensi 6H/1D/1W masih bisa dipilih lewat
`v_binance.strong_mode`: `entry` (1D penuh + 6H/1W searah), `strict` (semua TF),
`trend`, dan `loose`.

![Dashboard Sinyal Kuat (tampilan lama; kolom kini Candle 4H / ADX 4H)](screenshots/sinyal-kuat.png)

## Dashboard 15M

Aturan DMI/MACD yang sama, tetapi dievaluasi pada **candle 15M terakhir yang sudah
close** untuk satu timeframe saja — tanpa syarat konfluensi.

- **Candle pemicu harus searah**: hijau (`close > open`) untuk bullish, merah
  (`close < open`) untuk bearish. Tanpa syarat ini, DI/MACD yang tertinggal bisa
  memberi label "bullish" pada candle merah yang sedang turun.
- Cron berjalan **tiap menit**; pemindaian hanya dilakukan sekali per candle 15M,
  sehingga sinyal muncul ≤ 1 menit setelah candle close.
- Saat candle baru close dan tidak ada kandidat, **snapshot lama langsung
  dikosongkan** — bukan dipertahankan sampai 60 menit. `fast_max_age_minutes`
  tetap menjadi pengaman bila cron berhenti.
- Peringkat memakai ADX tertinggi, maksimal 5 per arah.
- Aset yang praktis dipatok (rentang 24 jam < 0,1%, mis. `RWUSDUSDT`) dan
  stablecoin tidak masuk universe sinyal.

![Dashboard 15M](screenshots/dashboard-15m.png)

## Notifikasi Telegram

Setiap kali muncul **entri baru** pada sinyal 15M, modul mengirim satu pesan ke Telegram:

```
🟢 BULLISH 15M — 3 sinyal
• NOMUSDT (PERP) · +1.24% · ADX 61.21
• LABUSDT (PERP) · +0.87% · ADX 51.23

🔴 BEARISH 15M — 2 sinyal
• STRKUSDT (PERP) · −2.10% · ADX 46.12
• NEARUSDT (PERP) · −0.95% · ADX 39.02

🕑 Candle 10/12 07:45 UTC
```

- BULLISH diurutkan dari kenaikan terbesar, BEARISH dari penurunan terdalam.
- Memakai bot Telegram Hermes di server yang sama; token dan chat id disimpan sebagai
  parameter Odoo (`v_binance.telegram_*`), bisa diganti dari **Settings ▸ Binance**.
- Snapshot pertama tidak dikirim, sehingga aktivasi tidak membanjiri chat.

## Arsitektur

```mermaid
flowchart LR
    A["ir.cron 15 menit"] --> B{candle baru close?}
    B -- belum --> A
    B -- ya --> C["GET /api/v3/klines"]
    C --> D[buang candle belum close]
    D --> E[MACD + DMI/ADX]
    E --> F[("v_binance.run + line")]
    A --> G[snapshot tren 7 hari]
    G --> H[("v_binance.trend")]

    T["ir.cron 1 menit"] --> U{candle 15M baru?}
    U -- belum --> T
    U -- ya --> V["spot + futures klines"]
    V --> W["sinyal 15M"]
    W --> X[("v_binance.fast")]
    X --> Y["Telegram: BULLISH / BEARISH"]

    S["snapshot sinyal kuat"] --> Z[("v_binance.strong")]
    F --> I[Dashboard / Graph / Pivot]
    H --> I
    X --> I
    Z --> I
```

```mermaid
erDiagram
    v_binance_timeframe ||--o{ v_binance_run : "timeframe_id"
    v_binance_run       ||--o{ v_binance_line : "run_id"
    v_binance_symbol    ||--o{ v_binance_line : "symbol_id"
    v_binance_symbol    ||--o{ v_binance_trend : "symbol_id"
    v_binance_symbol    ||--o{ v_binance_strong : "symbol_id"
    v_binance_symbol    ||--o{ v_binance_fast : "symbol_id"
```

Lapisan scanner (`binance_client.py`, `indicators.py`, `scanner.py`) tidak mengimpor Odoo,
sehingga bisa diuji tanpa database. Lapisan ORM hanya menyimpan hasil.

## Struktur repositori

```
.
├── v_binance/                  # modul Odoo 18
│   ├── models/                 # client (spot/futures), indikator, scanner, ORM,
│   │                           # dashboard builder, telegram, board_patch
│   ├── views/                  # list, form, graph, pivot, search, menu
│   ├── data/                   # 4 timeframe default + ir.cron 15 menit
│   ├── security/               # grup User/Manager + ACL
│   ├── migrations/             # pembersihan record usang saat upgrade
│   ├── wizard/                 # backfill (dengan batas tanggal)
│   ├── tests/                  # 48 test tanpa jaringan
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

> **Versi modul harus sama dengan serie server.** Dua hal diperiksa Odoo:
>
> 1. **Serie** (dua angka pertama) harus sama: server 18.2 hanya menerima `18.2.*`.
> 2. **Jumlah angka setelah serie maksimal tiga**: `18.2.10.3.0` valid
>    (serie + `10.3.0`), sedangkan `18.3.2.0.0` tidak valid untuk server 18.2.
>
> Pelanggaran aturan ini membuat Odoo menolak manifest dengan
> `ValueError: Module v_binance: invalid manifest`; modul tidak pernah dimuat
> dan aplikasi Binance hilang. Versi yang dipakai di repositori ini adalah
> **`18.2.10.3.0`** untuk server **18.2** (mesin lokal: `18.2alpha1`). Lihat
> `odoo-bin --version` untuk memastikan serie server. `install_v_binance.sh`
> menyesuaikan prefix serie otomatis saat menyalin modul.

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

Atau `./install_v_binance.sh NAMA_DB` — tanpa opsi ini modul **dipasang bila belum ada
dan diperbarui bila sudah ada** (Odoo hanya memasang state `uninstalled` untuk `-i` dan
hanya memperbarui yang `installed` untuk `-u`). Skrip mendeteksi service/config/addons_path,
menyesuaikan serie versi manifest, dan memakai `sudo` untuk menulis ke `/opt/odoo18/addons`
bila direktori itu tidak bisa diakses user biasa. `--dry-run` untuk melihat rencananya,
`--upgrade` bila hanya ingin memperbarui. Setelah terpasang, jalankan **Backfill** agar
grafik terisi.

## Pemakaian

| Menu | Fungsi |
|------|--------|
| **Dashboard** | Tren Naik (Top 10), Tren Turun (Top 10, perpetual), Peringkat 50 Naik, Peringkat 50 Turun, MACD % Top 5 (1D), Scan Terakhir |
| **Dashboard Sinyal Kuat** | 5 uptrend + 5 downtrend dari 3 candle harian searah + konfirmasi 4H |
| **Dashboard 15M** | 5 bullish + 5 bearish dari candle 15M terakhir, diperbarui tiap menit |
| **Sinyal** | Daftar `matched`, bisa dialihkan ke graph/pivot/list |
| **Analisis** | MACD % Top 5, Tren 7 Hari Naik/Turun, Peringkat Tren, Nilai MACD % per Simbol, Semua Sinyal Kuat, Semua Sinyal 15M |
| **Scan** | Riwayat per candle, sumber (cron/manual/backfill), tombol **Scan Ulang** |
| **Simbol** | Master simbol, harga terakhir, perubahan 7 hari, jumlah sinyal |
| **Konfigurasi ▸ Timeframe** | Ambang per TF, **Scan Sekarang**, **Backfill** (dari form) |
| **Konfigurasi ▸ Backfill** | Wizard backfill: pilih timeframe, jumlah candle, dan tanggal akhir |
| **Konfigurasi ▸ Pengaturan Binance** | Mode sinyal kuat, cakupan pemindaian, Telegram (token, chat id, uji kirim) |

![Sinyal per simbol](screenshots/sinyal.png)

Alur singkat:

1. Buka **Binance ▸ Konfigurasi ▸ Timeframe**, periksa ambang tiap TF.
2. Buka **Binance ▸ Konfigurasi ▸ Backfill**, pilih timeframe, jumlah candle, dan
   **data sampai tanggal** (default kemarin).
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
| `v_binance.strong_mode` | `1d4h` | `1d4h` (3 candle harian searah + konfirmasi 4H), atau mode lama `entry`/`trend`/`loose` |
| `v_binance.strong_universe` | `200` | Jumlah koin yang dipindai untuk sinyal kuat |
| `v_binance.strong_min_turnover` | `1000000` | Turnover 24 jam minimum kandidat sinyal kuat |
| `v_binance.strong_max_age_hours` | `12` | Umur maksimum sinyal kuat sebelum dicabut |
| `v_binance.strong_top` | `5` | Jumlah sinyal per arah |
| `v_binance.fast_top` | `5` | Jumlah sinyal 15M per arah |
| `v_binance.fast_universe` | `200` | Koin yang dipindai untuk sinyal 15M |
| `v_binance.fast_min_turnover` | `3000000` | Turnover 24 jam minimum sinyal 15M |
| `v_binance.fast_max_age_minutes` | `60` | Umur maksimum sinyal 15M |
| `v_binance.futures_base_url` | `https://fapi.binance.com` | Endpoint futures untuk perpetual |
| `v_binance.telegram_enabled` | `0` | Aktifkan notifikasi Telegram |
| `v_binance.telegram_token` | — | Token bot Telegram (dipakai Hermes) |
| `v_binance.telegram_chat_id` | — | Chat tujuan notifikasi |

Parameter timeframe (ambang, `min_bars`, jumlah simbol, buffer) ada di record
`v_binance.timeframe` dan bisa diedit langsung di list view.

## Pengujian

```bash
odoo -d NAMA_DB -i v_binance --test-enable --test-tags /v_binance --stop-after-init
```

**48 test** tanpa jaringan: nilai karakterisasi EMA/RMA/MACD/DMI, sifat arah DMI, batas kalender
candle (termasuk pergantian tahun), filter universe, aturan `matched`, alur simpan scan,
idempotensi, backfill, penyusunan dashboard, peringkat tren (termasuk pembuangan token saham),
serta 5 test baru `TestRankStrong1D` untuk aturan 3 candle harian + konfirmasi 4H.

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
- **Cron inline** di worker Odoo: ±3–5 detik per timeframe untuk 20–40 simbol, snapshot
  tren ±15 detik untuk ~150 kandidat, dan sinyal kuat 1D+4H ±10–20 detik untuk 200 koin.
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
git tag -a v18.2.10.3.0 -m "v_binance 18.2.10.3.0"
git push origin v18.2.10.3.0
gh release create v18.2.10.3.0 v_binance-18.2.10.3.0.zip \
  --title "v18.2.10.3.0 — Sinyal kuat 1D + konfirmasi 4H"
```
