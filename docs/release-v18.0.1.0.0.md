# v18.0.1.0.0 — Binance Multi-Timeframe Scanner untuk Odoo 18

Rilis pertama modul `v_binance`: pemindai Binance untuk timeframe **6H, 1D, 1W, 1M**
yang menyimpan hasilnya di Odoo dan menampilkannya sebagai grafik serta dashboard.

## Yang baru

- **Modul Odoo 18** `v_binance` — skrip `binance.py` dipindahkan ke dalam modul:
  klien HTTP, indikator, scanner, dan lapisan ORM yang terpisah.
- **Penyimpanan hasil** — `v_binance.run` (satu baris per candle) dan `v_binance.line`
  (satu baris per simbol), dengan constraint unik `(timeframe, candle)`.
- **Dashboard `board`** berisi 6 widget: sinyal per simbol, sinyal per timeframe,
  scan terakhir, MACD % 1D, ADX 1D, dan pivot sinyal.
- **Grafik & pivot bawaan Odoo** untuk deret waktu, tanpa JS kustom.
- **Cron tiap menit** yang idempoten, memakai kalender UTC dan jam server Binance.
- **Backfill** N candle terakhir agar grafik langsung berisi.
- **Konfigurasi per timeframe** dari UI: ambang `|MACD%|`, band ADX, slope,
  `min_bars`, jumlah simbol, buffer detik.

## Perbaikan atas `binance.py`

| Temuan | Perbaikan |
|---|---|
| Candle berjalan ikut dihitung (repaint) | hanya candle `close_time < now` yang dipakai |
| Ambang MACD absolut `[-100, +100]` | dinormalisasi `100 × MACD / harga`, ambang per TF |
| Gate ADX `≤ 20` untuk semua TF | band per TF, dimatikan di 1M (hanya 6,5% bar) |
| Penjadwalan modulo 15 menit | kalender UTC: 6H/1D/1W Senin/1M tanggal 1 |
| `len(df) < 30` terlalu longgar | `min_bars` 300/300/200/100 per TF |
| Universe bocor stablecoin | `USD1`, `RLUSD`, `USDE`, `XAUT`, dll. difilter |

Rincian angka pengukuran ada di [`REVIEW.md`](../REVIEW.md).

## Indikator

- MACD 12 / 26 / 9 — EMA `adjust=False`.
- DMI / ADX 14 — Wilder's RMA dengan seed SMA.
- Implementasi murni Python (±200 baris), tanpa numpy/pandas, karena image Odoo 18
  tidak menyertakan pandas.

## Kualitas

```
0 failed, 0 error(s) of 24 tests
```

24 test tanpa jaringan: nilai karakterisasi indikator, sifat arah DMI, batas kalender
candle (termasuk pergantian tahun), filter universe, aturan `matched`, alur simpan scan,
idempotensi, backfill, dan penyusunan dashboard.

## Instalasi

```bash
cp -r v_binance /path/ke/addons/
sudo chown -R odoo:odoo /path/ke/addons/v_binance
sudo -u odoo /usr/bin/odoo -c /etc/odoo/odoo.conf -d NAMA_DB -i v_binance --stop-after-init
sudo systemctl restart odoo
```

Atau `./install_v_binance.sh NAMA_DB`. Setelah terpasang, jalankan **Backfill** pada
timeframe yang diinginkan agar grafik terisi.

## Catatan

- **Restart** service setelah modul di-upgrade; registry yang berjalan tidak memuat
  field baru tanpa restart.
- Timeframe **1M** menghasilkan sedikit baris: dari 40 simbol teratas hanya ~7 yang
  punya ≥ 100 candle bulanan.
- Filter ini menandai "regime tanpa tren yang baru berbalik" (pre-breakout), bukan
  sinyal entry — belum divalidasi statistik pada 1D/1W/1M.

**Full changelog:** [`fcb2f03`](https://github.com/prihadi-r/v_binance/commit/fcb2f03)
