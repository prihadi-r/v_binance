# v18.3.2.0.0 — Dashboard 15M, aset perpetual, dan notifikasi Telegram

> **Perbaikan versi.** Rilis fitur ini semula memakai manifest `18.3.2.0.0`.
> String itu bukan versi yang sah untuk Odoo 18.2: serie server adalah `18.2`
> dan setelah serie hanya boleh ada maksimal tiga angka. Odoo karena itu
> menolak manifest (`invalid manifest`) dan modul tidak dimuat. Versi yang
> benar untuk server 18.2 adalah **`18.2.10.2.0`** (melanjutkan `18.2.9.0.0`).
> `install_v_binance.sh` sekarang menyesuaikan prefix serie otomatis dan
> berhenti dengan pesan jelas bila bentuk versinya tidak bisa dipakai.


Rilis ini menambah jalur sinyal cepat 15 menit, memperluas universe ke pasar
futures, dan mengirim sinyal baru ke Telegram.

## Sorotan

### Dashboard 15M

- Model `v_binance.fast` + board **Dashboard 15M**: 5 bullish dan 5 bearish.
- Aturan sama dengan sinyal kuat, dievaluasi pada **candle 15M terakhir**:
  ADX menembus 20 dari bawah **atau** ≥ 20 pada 3 bar, arah DI, histogram MACD.
- Peringkat memakai ADX tertinggi; bearish dibatasi aset perpetual.
- **Cron tiap menit** dengan pengaman: pemindaian hanya dilakukan bila ada candle
  15M baru, sehingga sinyal muncul ≤ 1 menit setelah close tanpa membanjiri API.
- Sinyal lebih tua dari 60 menit dicabut otomatis.

### Aset perpetual

- `FuturesClient` baru: `/fapi/v1` (time, ticker, klines, exchangeInfo).
- Universe = spot + **522 kontrak perpetual USDT**; simbol yang punya perpetual
  memakai data futures dan ditandai `PERP`.
- Daftar bearish (sinyal kuat maupun 15M) hanya menerima aset perpetual.
- Peringkat 50 Turun 7 hari juga dihitung dari universe perpetual saja.

### Sinyal kuat 6H/1D/1W

- Syarat ADX ganda: tembus 20 dari bawah **atau** 3 bar berturut ≥ 20.
- MACD dinilai dari **histogram** (`MACD > signal` / `< signal`), bukan garis nol.
- Tambahan **3 candle harian searah** (`G,G,G` / `R,R,R`).
- Masa berlaku 12 jam (`strong_max_age_hours`) + cron kedaluwarsa 30 menit,
  sehingga dashboard tidak pernah menampilkan sinyal basi.
- Tiga mode: `strict`, `entry`, `loose`.

### Notifikasi Telegram

- Satu pesan berisi dua kelompok; BULLISH diurutkan dari kenaikan terbesar,
  BEARISH dari penurunan terdalam.
- Memakai bot Hermes di server yang sama; token/chat id disimpan sebagai
  parameter Odoo, dapat diubah dari **Settings ▸ Binance** dan diuji lewat tombol.
- Snapshot pertama tidak dikirim agar tidak membanjiri chat.

## Perbaikan sinyal 15M

- Bullish wajib candle 15M terakhir **hijau**, bearish wajib **merah**; sebelumnya
  candle merah bisa dilabeli bullish karena DI/MACD tertinggal.
- Candle baru yang tidak menghasilkan sinyal langsung mengosongkan snapshot lama,
  jadi dashboard tidak menampilkan sinyal basi sampai 60 menit.
- Stablecoin dan aset berentang 24 jam < 0,1% (mis. `RWUSDUSDT` dengan ADX 91)
  dikeluarkan dari universe; ADX pada harga yang dipatok hanya derau.

## Perbaikan UI

- Menu **Konfigurasi ▸ Backfill** ditambahkan. Sebelumnya tombol Backfill hanya
  ada di header form Timeframe, sehingga tidak terlihat dari list.
- **Pengaturan Binance** kini memakai form TransientModel mandiri
  (`v_binance.settings`), tidak lagi action standalone ke `res.config.settings`
  yang memicu dialog "Oops" saat dibuka dari menu di Odoo 18.2.

## Perbaikan lain

- Halaman **Settings ▸ Binance** (mode sinyal kuat, cakupan, Telegram) — `target`
  action yang tidak valid di Odoo 18.2 dihapus.
- Snapshot sinyal kuat memakai **candle 6H** sebagai basis waktu.
- Kolom list memuat `dir3`, `change_pct`, `candle_6h`, dan status `PERP`.

## Pengujian

43 test otomatis tanpa jaringan (indikator, kalender, universe, alur scan,
peringkat tren, sinyal kuat, filter perpetual).

## Instalasi

```bash
cp -r v_binance /path/ke/addons/
sudo chown -R odoo:odoo /path/ke/addons/v_binance
sudo systemctl restart odoo
```

Setelah terpasang, jalankan **Backfill** sekali, lalu aktifkan Telegram di
**Settings ▸ Binance**.

> Untuk Odoo 18.0, ubah prefix versi di `__manifest__.py` menjadi `18.0.3.2.0`.

**Changelog penuh:** bandingkan `v18.2.1.9.0...v18.2.10.2.0`
