# Review `binance.py` — khusus timeframe 6H / 1D / 1W / 1M

Semua angka di bawah diukur langsung ke `data-api.binance.vision` (2 Des 2026, hanya candle yang
sudah close). Baris kode merujuk ke `binance.py` asli.

## Ringkasan

Skrip ini secara struktural terkunci ke 15m: interval, limit, ambang indikator, dan penjadwalan
semuanya konstanta 15m. Kalau dijalankan untuk 6H/1D/1W/1M, **4 hal membatalkan logika** (P0) dan
**7 hal menyimpang** (P1). Dua yang paling merusak: sinyal dihitung pada candle yang belum close
(repaint) dan ambang MACD absolut yang berskala harga.

---

## P0 — membatalkan hasil

### 1. Repaint: `iloc[-1]` adalah candle yang belum close (L150–172)

`/api/v3/klines` mengembalikan candle berjalan sebagai elemen terakhir. Terbukti:

| TF | open candle terakhir | close_time | sudah close? |
|----|----------------------|------------|--------------|
| 6h | 2026-12-02 00:00Z | 05:59:59.999Z | **belum** |
| 1d | 2026-12-02 00:00Z | 23:59:59.999Z | **belum** |
| 1w | 2026-11-30 00:00Z | 12-06 23:59:59.999Z | **belum** |
| 1M | 2026-12-01 00:00Z | 12-31 23:59:59.999Z | **belum** |

`curr_macd`, `curr_signal`, `curr_adx` (L151–158) dihitung dari harga yang masih bergerak, lalu
dibandingkan dengan `iloc[-2]`. Pada 15m ini gangguan kecil; pada **1W candle hidup seminggu** dan
**1M sebulan** — sinyal bisa berubah tiap jam dan tidak pernah "final".

Bukti ketidakstabilan: pada 6H, 2 dari 20 simbol (`NEARUSDT`, `NVDABUSDT`) berstatus *match* bila
candle berjalan ikut dihitung, dan *tidak match* bila hanya candle closed. Pada 1D/1W/1M sampel
kebetulan sama hari ini, tapi mekanismenya identik.

**Perbaikan:** buang baris terakhir — `df = df[df.close_time < server_now]` — sebelum indikator
dihitung, dan pakai df yang sama untuk perbandingan.

### 2. Ambang MACD `[-100, +100]` (L34–35, L167) tidak punya arti lintas TF

MACD adalah selisih EMA dalam satuan harga, jadi nilainya ikut skala harga aset **dan** panjang TF.
Nilai MACD terakhir:

| | 6h | 1D | 1W | 1M |
|---|---|---|---|---|
| BTCUSDT | −135.6 | **−3 830** | −1 770 | −864 |
| ETHUSDT | −5.1 | −129.0 | −86.0 | −182 |
| DOGEUSDT | 0.0006 | −0.0034 | −0.0093 | −0.0248 |

Konsekuensi: BTC/ETH **selalu** ditolak (|MACD| ≫ 100) di semua TF ≥ 1D, sedangkan alt murah
**selalu** lolos. Laju lolos filter MACD: 6h → BTC 9.7%, ETH 97%, lima alt lain 100%; 1D → BTC
4.7%; 1M → BTC 1.2%, ETH 41.5%, sisanya 100%. Jadi filter ini sebenarnya menyaring *harga nominal
aset*, bukan momentum.

**Perbaikan:** normalisasi `macd_pct = 100 * macd / close`. Distribusi p50 |MACD%| terukur:
6h ≈ 0.95, 1D ≈ 2.65, 1W ≈ 7.9, 1M ≈ 12.9 → band per TF (lihat tabel config di bawah).

### 3. Gate ADX `[0, 20]` (L36–37, L170) hampir mustahil di 1W/1M

Porsi bar dengan ADX ≤ 20: **6h 27.8%, 1D 27.4%, 1W 37.0%, 1M 6.5%** (median ADX 1M = 34, p90 = 66).
Karena filter mensyaratkan `ADX ≤ 20` **dan** `ADX naik`, 1M praktis tidak pernah menghasilkan
kandidat; 1W sangat jarang.

Catatan: `ADX_MIN = -20` (L36) adalah konfigurasi mati — ADX tidak pernah negatif. Docstring L10–11
menyebut `[-5, +5]` dan MACD `[-100, +200]`, sedangkan kode memakai `[-20, +20]` dan `[-100, +100]`:
dokumentasi dan kode sudah berbeda.

**Perbaikan:** 1M → gate ADX dimatikan (atau ≤ 30) dan slope 2 bar; 6H/1D/1W → batas atas 25.

### 4. Penjadwalan modulo 15 menit (L239–250)

`interval = 15 * 60` (L245) dan `now_ts % interval` (L246) hanya benar untuk 15m. Untuk TF lain:

- **6H** — kebetulan benar (6 jam membagi 24 jam).
- **1D** — benar (00:00 UTC).
- **1W** — **salah 3 hari**. Epoch 0 = Kamis 1970-01-01, jadi `now % 604800` align ke Kamis
  00:00 UTC, padahal candle weekly Binance tutup **Senin 00:00 UTC**. Scheduler akan memicu scan di
  tengah candle.
- **1M** — **tidak mungkin** dengan modulo: `30 * 86400` bukan panjang bulan. Hari ini akan memicu
  3 Des, bukan 1 Des, dan bergeser tiap bulan.

**Perbaikan:** hitung next close dengan kalender UTC (`Senin 00:00`, `tgl 1 00:00`), dan sinkronkan
jam ke `/api/v3/time` (jitter jam lokal 1–2 detik cukup untuk masuk ke candle yang belum close).

---

## P1 — menyimpang / menyulitkan

### 5. Tidak ada parameterisasi TF
`process_symbol` memanggil `fetch_symbol_klines(symbol)` **tanpa argumen** (L143), jadi `interval`
dan `limit` tidak pernah dipropagasi; `run_batch_scan()` juga tanpa parameter TF. `LIMIT = 96`
(L30) berarti: 6H hanya 24 hari, 1D 96 hari, 1M 96 bulan (dan tidak semua simbol punya). Pakai 1000.

### 6. Guard `len(df) < 30` (L144) terlalu longgar
Error warm-up ADX dihitung terhadap riwayat penuh BTC 1W (485 bar): **n=30 → 86%**, n=40 → 45%,
n=50 → 17%, n=60 → 16%, n=80 → 3.4%, n=96 → 1.1%, n=150 → 0%. Artinya koin dengan 30–60 bar
menghasilkan ADX yang galat puluhan persen — dan `min_periods` tidak diset sehingga tidak ada NaN
yang menandai warm-up. Minimal ~200 bar (1M: sesuaikan, lihat #7).

### 7. Universe berbasis volume 24 jam salah horizon untuk 1W/1M — dan bocor
Top-20 volume 24 jam saat ini memuat `USD1USDT`, `RLUSDUSDT`, `UUSDT` (stablecoin, tidak ada di
`excluded_bases`, L47), plus token saham (`NVDABUSDT`, `SOXLBUSDT`, `SKHYBUSDT`, `SNDKBUSDT`).
Untuk 1M, dari 40 simbol teratas hanya **7** yang punya ≥ 100 candle bulanan dan 14 yang punya ≥ 60:

```
BTC 112  ETH 112  BNB 109  LTC 108  ADA 104  XRP 103  TRX 102  LINK 95  ZEC 93
DOGE 89  BCH 85   SOL 76   UNI 75   NEAR 74  PEPE 43   SUI 43   WLD 41   TAO 32
ENA 32   VANA 24  TRUMP 23 BERA 22  PUMP 15  WLFI 15   EUL 14   U 11    HYPE 3
NVDAB 6  SOXLB 6  SKHYB 5  MSTRB 6  GOOGLB 5
```

Konsekuensi praktis: "scanner 1M" hanya bisa menganalisis ~5–7 koin kalau universe-nya volume 24 jam.
Ranking harus memakai turnover pada TF itu sendiri + filter umur listing.

### 8. Slope 1 bar (L161, L164) tidak informatif di 1M
`curr > prev` pada 1M berarti "bulan ini vs bulan lalu" — dengan `ewm(alpha=1/14)` perubahannya
sangat kecil dan lambat, dan satu titik data tidak menandakan arah. Pakai slope k-bar
(`s.iloc[-1] - s.iloc[-1-k]`) atau median selisih 2–3 bar.

### 9. Zona waktu campur
L78 `pd.to_datetime(..., unit="ms")` → naive **UTC**; L195 & L248 `datetime.now()`/`fromtimestamp`
→ lokal (**WIB, UTC+7**). Untuk 1D/1W/1M batas candle adalah UTC, jadi tampilan "run pukul 07:00"
vs candle 00:00 UTC mudah menyesatkan. Pakai `utc=True` dan tampilkan UTC eksplisit.

### 10. Penanganan error menelan kegagalan
`except Exception` (L188) mengubah error jadi baris yang lalu **dibuang** di L208 (`status == "OK"`
saja). Simbol yang gagal hilang tanpa jejak, dan L236 tetap mencetak "Processed len(df)/TOP_N".
Tidak ada `Session`, retry, backoff, atau penanganan 429/418 (IP ban) — padahal untuk 4 TF × 20
simbol dengan `limit=1000` (weight 5/req) ini rutin kena rate limit bila diulang cepat.

### 11. `ewm(adjust=False)` tanpa `min_periods` + seed Wilder
`ewm(alpha=1/period, adjust=False)` bukan Wilder's RMA yang sebenarnya (yang memakai SMA sebagai
seed). Biasanya biasnya kecil, tapi pada bar yang sedikit (kasus 1M) bias ini bergabung dengan galat
warm-up di #6. Set `min_periods=period` agar tidak ada nilai sebelum indikator matang.

---

## Catatan desain (bukan bug, tapi menentukan cara pakai)

Kombinasi `ADX ≤ 20` + `ADX naik` + `MACD di sekitar nol` + `signal naik` = **"regime tanpa tren
yang baru mulai berbalik"** (pre-breakout). Itu ide yang wajar, tetapi di 1D/1W/1M jumlah sampel per
aset hanya ~100 (1M) sehingga filter ini **tidak bisa divalidasi** secara statistik. Sebelum dipakai
untuk keputusan, simpan hasil ke CSV dan backtest pada candle closed; jangan menilai dari satu kali
jalan.

Juga: `1M` (huruf besar) = monthly. `1m` = **menit**. Salah huruf akan menarik candle menit secara
diam-diam tanpa error — pastikan konstanta TF persis `"6h"`, `"1d"`, `"1w"`, `"1M"`.

---

## Konfigurasi per TF yang disarankan (dari pengukuran di atas)

| TF | interval | limit | min_bars | \|MACD%\| maks | band ADX | slope |
|----|----------|-------|----------|----------------|----------|-------|
| 6H | `6h` | 1000 | 300 | 3.0 | 0–25 | 1 bar |
| 1D | `1d` | 1000 | 300 | 7.0 | 0–25 | 1 bar |
| 1W | `1w` | 1000 | 200 | 18 | 0–25 | 1 bar |
| 1M | `1M` | 1000 | 100 (+ filter umur universe) | 35 | mati (atau 0–30) | 2 bar |

Ambang `|MACD%|` diambil ≈ 3× p50 terukur per TF; kalibrasi ulang setelah data logging terkumpul.

---

## Patch

`binance_mtf.py` di folder ini: versi 6H/1D/1W/1M dengan keempat P0 diperbaiki, `Session`+retry,
`min_periods`, jam server, dan scheduler kalender UTC. Hasil jalan nyata:

```
6h : 3 match / 19 simbol  (ZEC, NEAR, NVDA)
1d : 0 match / 15 simbol  (5 simbol dilewati: riwayat < 300 bar)
1w : 0 match / 10 simbol  (10 dilewati: riwayat < 200 bar)
1M : 0 match /  5 simbol  (15 dilewati: riwayat < 100 bulan)
```

Baris terakhir memperlihatkan #7 secara langsung: dengan universe volume 24 jam, 1M hanya menyisakan
5 koin yang layak dianalisis.
