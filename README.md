<!--
README ini mengikuti panduan GitHub:
https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-readmes
Struktur: judul → badge → deskripsi singkat → gambar → daftar isi → isi → lisensi.
-->

# Binance Multi-Timeframe Scanner untuk Odoo

[![Odoo](https://img.shields.io/badge/Odoo-18.2-875A7B?logo=odoo&logoColor=white)](https://www.odoo.com)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-15-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org)
[![License](https://img.shields.io/badge/License-LGPL--3-blue.svg)](https://www.gnu.org/licenses/lgpl-3.0)
[![Tests](https://img.shields.io/badge/tests-24%20passed-brightgreen)](#pengujian)
[![Indicators](https://img.shields.io/badge/indikator-MACD%20%2B%20DMI%2FADX-informational)](#indikator)
[![Timeframes](https://img.shields.io/badge/timeframe-6H%20%7C%201D%20%7C%201W%20%7C%201M-important)](#timeframe)

Pemindai pasar Binance untuk **6H, 1D, 1W, dan 1M** yang menyimpan hasilnya di Odoo 18
dan menampilkannya sebagai **grafik serta dashboard**. Repositori ini berisi modul Odoo
`v_binance`, skrip Python asli, hasil review teknisnya, dan skrip instalasi.

![Dashboard Binance di Odoo](screenshots/dashboard_full.png)

---

## Daftar isi

- [Latar belakang](#latar-belakang)
- [Fitur](#fitur)
- [Indikator](#indikator)
- [Timeframe](#timeframe)
- [Arsitektur](#arsitektur)
- [Struktur repositori](#struktur-repositori)
- [Instalasi](#instalasi)
- [Pemakaian](#pemakaian)
- [Konfigurasi](#konfigurasi)
- [Pengujian](#pengujian)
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
Modul Odoo ini adalah versi yang sudah diperbaiki sekaligus tempat penyimpanan hasil.

## Fitur

- **Hanya candle closed** — candle yang masih berjalan dibuang sebelum indikator dihitung,
  jadi sinyal final dan bisa direproduksi.
- **MACD ternormalisasi** — `100 × MACD / harga`, sehingga ambangnya berlaku lintas aset
  dan lintas timeframe.
- **Konfigurasi per timeframe** — ambang MACD, band ADX, slope, `min_bars`, jumlah simbol,
  dan buffer detik bisa diubah dari UI (`Binance ▸ Konfigurasi ▸ Timeframe`).
- **Penjadwalan kalender UTC** — 6H `00/06/12/18`, 1D `00:00`, 1W Senin `00:00`,
  1M tanggal 1 `00:00`, disinkronkan ke jam server Binance.
- **Idempoten** — satu candle hanya dipindai sekali per timeframe (`unique` constraint);
  cron yang terlewat atau dobel tidak menduplikasi data.
- **Backfill** — menghitung ulang N candle terakhir agar grafik langsung berisi.
- **Grafik siap pakai** — graph, pivot, dan dashboard `board` bawaan Odoo tanpa JS kustom.
- **Tanpa dependensi tambahan** — indikator ditulis murni Python; tidak butuh pandas/numpy.
- **24 test otomatis** yang berjalan tanpa jaringan.

## Indikator

| Indikator | Parameter | Catatan |
|---|---|---|
| MACD | 12 / 26 / 9 | EMA `adjust=False`, nilai pertama sebagai seed |
| DMI / ADX | 14 | Wilder's RMA dengan seed SMA (bukan `ewm` biasa) |
| MACD % | — | `100 × MACD / close`, dipakai sebagai ambang dan measure grafik |

Implementasi ada di [`v_binance/models/indicators.py`](v_binance/models/indicators.py) dan
diuji terhadap nilai karakterisasi + sifat matematis (tren naik → `+DI ≈ 100`, `ADX = 100`).

## Timeframe

Nilai default hasil kalibrasi distribusi `|MACD%|` dan ADX per timeframe:

| TF | Interval | Limit | `min_bars` | `\|MACD%\|` maks | Band ADX | Slope |
|----|----------|-------|------------|------------------|----------|-------|
| 6H | `6h` | 1000 | 300 | 3.0 | 0–25 | 1 bar |
| 1D | `1d` | 1000 | 300 | 7.0 | 0–25 | 1 bar |
| 1W | `1w` | 1000 | 200 | 18.0 | 0–25 | 1 bar |
| 1M | `1M` | 1000 | 100 | 35.0 | mati | 2 bar |

> `1M` (huruf besar) = bulan, `1m` = menit. Salah huruf akan menarik candle menit
> tanpa error.

## Arsitektur

```mermaid
flowchart LR
    A[ir.cron tiap menit] --> B{candle baru close?}
    B -- belum --> A
    B -- ya --> C["GET /api/v3/klines"]
    C --> D[buang candle belum close]
    D --> E[MACD + DMI/ADX]
    E --> F[("v_binance.run + line")]
    F --> G[Graph / Pivot / Dashboard]
```

```mermaid
erDiagram
    v_binance_timeframe ||--o{ v_binance_run : "timeframe_id"
    v_binance_run       ||--o{ v_binance_line : "run_id"
    v_binance_symbol    ||--o{ v_binance_line : "symbol_id"
```

Lapisan scanner (`binance_client.py`, `indicators.py`, `scanner.py`) tidak mengimpor Odoo,
sehingga bisa diuji tanpa database. Lapisan ORM hanya menyimpan hasil.

## Struktur repositori

```
.
├── v_binance/                  # modul Odoo 18
│   ├── models/                 # client, indikator, scanner, ORM, dashboard
│   ├── views/                  # list, form, graph, pivot, search, menu
│   ├── data/                   # 4 timeframe default + ir.cron
│   ├── security/               # grup User/Manager + ACL
│   ├── wizard/                 # backfill
│   ├── tests/                  # 24 test (tanpa jaringan)
│   └── README.md               # dokumentasi modul
├── screenshots/                # tangkapan layar dashboard & grafik
├── binance_original.py         # skrip asli (bahan review)
├── binance_mtf.py              # perbaikan 6H/1D/1W/1M versi CLI
├── REVIEW.md                   # review teknis + angka pengukuran
├── install_v_binance.sh        # pasang/upgrade di instance systemd
└── v_binance-18.0.1.0.0.zip    # arsip siap unggah
```

## Instalasi

### Odoo 18 (Community/Enterprise)

Prasyarat: Odoo 18 dan modul `board` (ikut terpasang sebagai dependensi). Tidak perlu API key —
Binance market data bersifat publik.

> **Versi modul harus sama dengan serie server.** Odoo menolak modul yang prefix versinya
> berbeda: `18.0.1.0.0` hanya terpasang di 18.0, `18.2.1.0.0` hanya di 18.2. Kalau Odoo
> menandai modul sebagai *uninstallable*, hampir selalu ini sebabnya. Ubah angka `18.x` pertama
> di `v_binance/__manifest__.py` sesuai server (`odoo-bin --version`).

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
tambahkan `--dry-run` untuk melihat rencananya). Setelah terpasang, jalankan **Backfill**
agar grafik terisi.

### Docker

```bash
docker run -d --name odoo-vbinance \
  -v "$PWD/v_binance:/mnt/extra-addons/v_binance" \
  -p 8069:8069 odoo:18.0

docker exec odoo-vbinance odoo -d vbinance -i v_binance --stop-after-init
```

> Setelah mengubah kode model, jalankan `-u v_binance` lalu **restart** service.
> Registry yang berjalan tidak memuat field baru tanpa restart.

## Pemakaian

| Menu | Fungsi |
|------|--------|
| **Dashboard** | 6 widget: sinyal per simbol, sinyal per timeframe, scan terakhir, MACD % 1D, ADX 1D, pivot sinyal |
| **Sinyal** | Daftar `matched`, bisa dialihkan ke graph/pivot/list |
| **Analisis** | Grafik MACD % dan pivot sinyal |
| **Scan** | Riwayat tiap candle, sumber (cron/manual/backfill), tombol **Scan Ulang** |
| **Simbol** | Master simbol, harga terakhir, jumlah sinyal |
| **Konfigurasi ▸ Timeframe** | Ambang per TF, **Scan Sekarang**, **Backfill** |

![Grafik sinyal per simbol](screenshots/sinyal_graph.png)

Alur singkat:

1. Buka **Binance ▸ Konfigurasi ▸ Timeframe**, periksa ambang tiap TF.
2. Klik **Backfill** (mis. 30 candle) sekali untuk mengisi deret waktu.
3. Biarkan cron berjalan; tiap candle close, scan baru tersimpan otomatis.
4. Ubah ambang kapan saja, lalu **Scan Ulang** pada candle terakhir untuk melihat efeknya.

## Konfigurasi

Parameter `ir.config_parameter` (Settings ▸ Technical ▸ Parameters):

| Key | Default | Keterangan |
|-----|---------|------------|
| `v_binance.base_url` | `https://data-api.binance.vision` | Ganti bila memakai mirror/proxy |
| `v_binance.timeout` | `20` | Timeout HTTP (detik) |

Parameter operasional ada di record `v_binance.timeframe` (bisa diedit langsung di list view).

## Pengujian

```bash
odoo -d NAMA_DB -i v_binance --test-enable --test-tags /v_binance --stop-after-init
```

```
0 failed, 0 error(s) of 24 tests
```

Cakupan: nilai karakterisasi EMA/RMA/MACD/DMI, sifat arah DMI, batas kalender candle
(termasuk pergantian tahun), filter universe (stablecoin/fiat), aturan `matched`,
alur simpan scan, idempotensi, backfill, dan penyusunan dashboard.

Skrip CLI `binance_mtf.py` bisa diuji tanpa Odoo:

```bash
python3 binance_mtf.py 6h
```

## Review skrip asli

[`REVIEW.md`](REVIEW.md) memuat 4 temuan P0 dan 7 temuan P1 beserta angka hasil pengukuran
langsung ke `data-api.binance.vision`. Ringkasnya:

- repaint candle berjalan (terverifikasi pada 6H: 2 dari 20 simbol berubah status),
- MACD absolut vs skala harga (BTC 1D `MACD = −3 830`, DOGE 1D `= −0.0034`),
- gate ADX `≤ 20` hanya 6,5% bar di 1M,
- penjadwalan modulo yang salah 3 hari untuk 1W dan tidak mungkin untuk 1M.

## Batasan

- **1M tipis**: dari 40 simbol teratas, hanya ~7 yang punya ≥ 100 candle bulanan, sehingga
  timeframe 1M wajar menghasilkan sedikit baris.
- **Bukan sinyal trading**: filter ini menandai "regime tanpa tren yang baru berbalik"
  (pre-breakout). Di 1D/1W/1M sampel per aset hanya ~100, jadi belum bisa divalidasi
  statistik tanpa backtest pada candle closed.
- **Cron inline** di worker Odoo (~3–5 detik per timeframe untuk 20–40 simbol).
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

Tambahkan lewat halaman repositori GitHub (**About ▸ ⚙ ▸ Topics**) atau:

```bash
gh repo edit --add-topic odoo,odoo18,binance,cryptocurrency,technical-analysis,macd,adx,dmi,python,trading-scanner,odoo-addon,market-data
```

`odoo` · `odoo18` · `odoo-addon` · `binance` · `cryptocurrency` · `technical-analysis` ·
`macd` · `adx` · `dmi` · `trading-scanner` · `market-data` · `python`

Untuk merilis versi, gunakan tag yang mengikuti versi modul:

```bash
git tag -a v18.2.1.9.0 -m "v_binance 18.2.1.9.0"
git push origin v18.2.1.9.0
```

Badge rilis opsional (aktif setelah repo publik):

```markdown
[![Release](https://img.shields.io/github/v/release/USERNAME/REPO?sort=semver)](https://github.com/USERNAME/REPO/releases)
[![Last commit](https://img.shields.io/github/last-commit/USERNAME/REPO)](https://github.com/USERNAME/REPO/commits)
```
