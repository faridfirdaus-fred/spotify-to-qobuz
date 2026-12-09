# Spotify Liked Songs → Qobuz Playlist

CLI Python ringan (**zero external dependencies**, 100% lokal) untuk memindahkan **Spotify Liked Songs** (hasil export CSV dari [Exportify](https://exportify.net)) ke **Qobuz Playlist** dengan urutan terjaga.

## Fitur Utama
- **Tanpa Spotify Developer App:** Cukup export CSV dari Exportify (tetap jalan walau akun Spotify sudah Free).
- **2-Tier Matching Akurat:**
  1. **Exact ISRC Match:** Mencocokkan kode ISRC secara eksak (~100% akurat) dan otomatis **memilih versi Hi-Res** (24-bit/192kHz > 24-bit/96kHz > 16-bit/44.1kHz) yang `streamable`.
  2. **Scored Fuzzy Fallback:** Jika ISRC berbeda antar-region/label, mencocokkan berdasarkan judul + artis + durasi (±3 detik) + penalti otomatis agar tidak tertukar antara versi studio vs *live/remix/karaoke*.
- **Checkpoint & Resume Otomatis:** Progress disimpan ke `.s2q_cache.json`. Jika dihentikan dengan `Ctrl+C` di tengah jalan, jalankan ulang perintah yang sama untuk melanjutkan tanpa mengulang search dari awal.
- **Dry-Run & Laporan CSV:** Menghasilkan `reports/migration_report.csv` dan `reports/unmatched.csv` untuk mengecek lagu yang tidak ditemukan atau berstatus `needs_review`.

---

## Cara Pakai

### 1. Export Liked Songs dari Spotify
1. Buka **[https://exportify.net](https://exportify.net)** dan login dengan akun Spotify kamu.
2. Klik **Export** di baris **Liked Songs**.
3. Simpan file CSV-nya (misalnya `liked_songs.csv`) ke dalam folder proyek ini.

### 2. Ambil Token Qobuz dari Browser
1. Buka **[https://play.qobuz.com](https://play.qobuz.com)** dan login ke akun Qobuz kamu.
2. Buka **DevTools** (`F12` atau `Ctrl+Shift+I`) → tab **Network** → filter `api.json`.
3. Klik sembarang menu di Qobuz (mis. Favorites/Playlists) lalu klik salah satu request ke `www.qobuz.com/api.json/0.2/...`.
4. Di bagian **Request Headers**, salin nilai:
   - `X-User-Auth-Token`
   - `X-App-Id` *(opsional — jika kosong, skrip akan mencoba auto-detect dari `play.qobuz.com`)*
5. Buat file `.env` dari `.env.example`:
   ```bash
   cp .env.example .env
   ```
   Lalu isi `QOBUZ_USER_AUTH_TOKEN` (dan `QOBUZ_APP_ID`).

### 3. Uji Coba dengan Dry-Run (Disarankan)
Jalankan dari folder `spotify-to-qobuz` (tidak perlu `pip install` karena pure Python stdlib):

```bash
# Coba 20 lagu pertama tanpa mengubah akun Qobuz
PYTHONPATH=src python3 -m spotify_to_qobuz liked_songs.csv --limit 20 --dry-run
```

### 4. Jalankan Migrasi Penuh ke Qobuz Playlist
```bash
PYTHONPATH=src python3 -m spotify_to_qobuz liked_songs.csv --playlist-name "Spotify Liked Songs"
```

### Opsi Berguna Lainnya
- `--playlist-id 12345678` — Tambahkan ke playlist Qobuz yang sudah ada (otomatis skip lagu yang sudah ada di playlist tersebut).
- `--reverse` — Balik urutan lagu menjadi *oldest-first*.
- `--skip-review` — Hanya masukkan lagu dengan confidence tinggi (`matched_isrc` & `matched_fuzzy`), lewati `needs_review`.
- `--also-favorite` — Selain masuk playlist, tambahkan juga semua lagu yang cocok ke **Qobuz Favorites**.
- `--delay 0.35` — Perlambat jeda antar request API (default `0.25` detik).
- `--no-cache` — Abaikan `.s2q_cache.json` dan cari ulang semua lagu.

---

## Menjalankan Unit Test
```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```
