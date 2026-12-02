# Binance Multi-Timeframe Scanner (Odoo 18)

Modul Odoo yang memindai pasangan USDT di Binance pada timeframe **6H, 1D, 1W, 1M**,
menyimpan hasilnya di database, lalu menampilkannya sebagai **grafik dan dashboard**.

Skrip Python asli (`binance.py`) sudah dipindahkan ke dalam modul: logika HTTP, indikator,
dan scanner terpisah dari lapisan ORM, sehingga bisa diuji tanpa database.

## Isi

| Path | Isi |
|------|-----|
| `models/binance_client.py` | Klien HTTP Binance (`/api/v3/time`, `/ticker/24hr`, `/klines`) dengan retry/backoff |
| `models/indicators.py` | EMA, Wilder RMA, MACD, DMI/ADX — **pure Python**, tanpa pandas/numpy |
| `models/scanner.py` | Kalender candle UTC, pemilihan universe, evaluasi sinyal, backfill |
| `models/timeframe.py` | Konfigurasi per timeframe (ambang, limit, warm-up) |
| `models/run.py` | `v_binance.run` (satu baris per candle) + `v_binance.line` (per simbol) + cron |
| `models/symbol.py` | Master simbol (harga terakhir, turnover, jumlah sinyal) |
| `models/dashboard.py` | Penyusun isi dashboard `board.board` |
| `views/*.xml` | List, form, **graph**, **pivot**, search, menu, dashboard |
| `data/` | 4 timeframe default + ir.cron tiap menit |
| `tests/` | 24 test: indikator, kalender, universe, alur scan, dashboard |

## Model data

```
v_binance.timeframe   konfigurasi per TF (6H/1D/1W/1M)
  └── v_binance.run      satu baris per (timeframe, candle)
        └── v_binance.line   satu baris per simbol pada candle itu
v_binance.symbol      master simbol
```

* `v_binance.run.candle_time` = waktu buka candle (UTC) yang sudah **close**.
* `v_binance.line` menyimpan `close`, `macd`, `macd_pct`, `macd_signal`, `adx`, `+di`, `-di`,
  empat flag kondisi, dan `matched`.
* Unik: satu candle hanya dipindai sekali per timeframe (`unique(timeframe_id, candle_time)`).
* Agregat per candle untuk grafik: `run.avg_macd_pct` dan `run.avg_adx` (agregator `avg`).

## Cara kerja

1. `ir.cron` berjalan **tiap menit** → `_cron_dispatch()`.
2. Untuk tiap timeframe aktif, dihitung candle terakhir yang sudah close memakai **jam server
   Binance** dan kalender UTC (6H: 00/06/12/18, 1D: 00:00, 1W: Senin 00:00, 1M: tanggal 1 00:00).
3. Bila candle itu belum punya run, scanner mengambil klines, **membuang candle yang belum close**,
   menghitung indikator, lalu menyimpan `run` + `line`.
4. Idempoten: cron yang terlewat atau berjalan dua kali tidak membuat duplikat.

## Perbedaan penting dari `binance.py`

| Aspek | `binance.py` | modul ini |
|-------|--------------|-----------|
| Candle terakhir | ikut candle berjalan (repaint) | hanya candle `close_time < now` |
| Ambang MACD | absolut `[-100, +100]` | `100 * MACD / harga` (bebas skala) |
| Gate ADX | selalu `≤ 20` | per TF, bisa dimatikan (1M) |
| Penjadwalan | modulo 15 menit | kalender UTC + jam server |
| Warm-up | `len(df) < 30` | `min_bars` per TF (300/300/200/100) |
| Universe | 24 jam, tanpa filter | 24 jam + buang stablecoin/fiat/token emas |
| Penyimpanan | print ke stdout | tabel Odoo + grafik + riwayat |

Ambang default per timeframe (hasil kalibrasi di `REVIEW.md`):

| TF | `|MACD%|` maks | Band ADX | Slope | min_bars |
|----|----------------|----------|-------|----------|
| 6H | 3.0 | 0–25 | 1 | 300 |
| 1D | 7.0 | 0–25 | 1 | 300 |
| 1W | 18.0 | 0–25 | 1 | 200 |
| 1M | 35.0 | mati | 2 | 100 |

Semua nilai bisa diubah dari **Binance ▸ Konfigurasi ▸ Timeframe** (list editable).

## Pemakaian

* **Dashboard** – 6 widget: sinyal per simbol, sinyal per timeframe, scan terakhir,
  MACD % 1D, ADX 1D, pivot sinyal.
* **Sinyal** – daftar `matched`, bisa dialihkan ke graph/pivot.
* **Analisis ▸ MACD % / Pivot** – grafik deret waktu.
* **Scan** – riwayat tiap candle; tombol **Scan Ulang** mengulang candle yang sama setelah
  ambang diubah.
* **Timeframe** – tombol **Scan Sekarang** dan **Backfill** (menghitung ulang N candle terakhir
  supaya grafik langsung berisi).

### Backfill

`Backfill` membuat run bertanda `source = backfill` untuk N candle terakhir. Candle yang sudah
punya run dilewati. Cocok dipakai sekali setelah instalasi agar grafik tidak kosong.

## Instalasi

Prasyarat: Odoo 18 (Community/Enterprise), modul `board` (ikut terpasang otomatis).

```bash
cp -r v_binance /path/ke/addons/          # direktori di addons_path
sudo chown -R odoo:odoo /path/ke/addons/v_binance
sudo systemctl restart odoo
# lalu: Apps ▸ Update Apps List ▸ cari "Binance" ▸ Install
```

Atau lewat CLI:

```bash
sudo -u odoo /usr/bin/odoo -c /etc/odoo/odoo.conf -d NAMA_DB -i v_binance --stop-after-init
sudo systemctl restart odoo
```

Setelah terpasang, jalankan **Backfill 30 candle** untuk mengisi grafik.

## Konfigurasi opsional (`ir.config_parameter`)

| Key | Default | Keterangan |
|-----|---------|------------|
| `v_binance.base_url` | `https://data-api.binance.vision` | Ganti bila memakai mirror/proxy |
| `v_binance.timeout` | `20` | Timeout HTTP (detik) |

## Catatan operasional

* Cron berjalan inline di worker: ±3–5 detik per timeframe untuk 20–40 simbol. Rate limit Binance
  (weight) jauh di bawah batas; `klines` dengan `limit=1000` berbobot 5.
* Data Binance bersifat publik, tidak perlu API key.
* Waktu ditampilkan mengikuti zona user (Odoo), sedangkan batas candle selalu UTC.
* Bila kode model berubah, **restart** service Odoo: registry yang sudah berjalan tidak otomatis
  memuat field baru.
* Dashboard disusun ulang setiap modul di-*upgrade* (`<function model="v_binance.dashboard">`),
  karena `board.board` menyimpan id aksi numerik.

## Test

```bash
odoo -d NAMA_DB -i v_binance --test-enable --test-tags /v_binance --stop-after-init
```

24 test, semuanya lulus tanpa jaringan (klien Binance dipalsukan).
