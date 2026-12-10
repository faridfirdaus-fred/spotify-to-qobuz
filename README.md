# spotify-to-qobuz

A lightweight, **zero-dependency** Python CLI to migrate **Spotify Liked Songs** (via [Exportify](https://exportify.net) CSV) to a **Qobuz Playlist** (and optionally Qobuz Favorites) with **ISRC exact matching**, **Hi-Res audio prioritization**, and **resumable checkpointing**.

![Terminal Migration Demo](assets/terminal-demo.png)

## Why This Exists
- **No Spotify Developer App required:** Works directly from an Exportify CSV export (which includes ISRC codes), avoiding Spotify's developer app & Premium restrictions.
- **100% local & privacy-first:** Runs entirely on your machine with Python's standard library—no third-party transfer servers, no external dependencies to install.
- **Built for large libraries (1,000+ tracks):** Supports rate-limiting, retry/backoff, atomic JSON checkpointing for safe `Ctrl+C` resume, and audit CSV reports.

## Key Features
- **2-Tier Track Matching Engine:**
  1. **Tier 1 — Exact ISRC Match:** Matches tracks by International Standard Recording Code and automatically selects the highest-quality **streamable** release (e.g., `Hi-Res 24-bit/192kHz` > `24-bit/96kHz` > `16-bit/44.1kHz`).
  2. **Tier 2 — Scored Fuzzy Fallback:** When ISRCs differ across regions/labels, scores candidates using normalized title, artist, album, and duration tolerance (±3s), with automatic penalties to avoid studio vs. *live/remix/karaoke* mismatches.
- **Order Preservation:** Preserves your exact Spotify Liked Songs order (or use `--reverse` for oldest-first).
- **Resumable Checkpointing:** Saves progress incrementally to `.s2q_cache.json` using atomic writes. Stop anytime with `Ctrl+C` and re-run to resume.
- **Dry-Run & Audit Reports:** Generates `reports/migration_report.csv` (all tracks, scores, Qobuz URLs, audio quality) and `reports/unmatched.csv` (`not_found` + `needs_review` tracks for quick manual review).
- **Flexible Targets:** Create a new playlist, append to an existing `--playlist-id` (auto-deduplicated), and optionally mirror to Qobuz Favorites (`--also-favorite`).

---

## Quick Start

### 1. Export Spotify Liked Songs
1. Open **[https://exportify.net](https://exportify.net)** and sign in with Spotify (read-only).
2. Click **Export** next to **Liked Songs** and save the CSV (e.g., `Liked_Songs.csv`) in the project directory.

### 2. Configure Qobuz Session Credentials
1. Log in to **[https://play.qobuz.com](https://play.qobuz.com)** in your browser.
2. Open **DevTools** (`F12`) → **Network** tab → filter by `api.json`.
3. Click any section (e.g., Favorites/Playlists), select a request to `www.qobuz.com/api.json/0.2/...`, and copy from **Request Headers**:
   - `X-User-Auth-Token`
   - `X-App-Id` *(optional — auto-detected from `play.qobuz.com` if omitted)*
4. Create `.env` from `.env.example`:
   ```bash
   cp .env.example .env
   ```
   ```env
   QOBUZ_USER_AUTH_TOKEN=your_token_here
   QOBUZ_APP_ID=your_app_id_here
   ```

### 3. Run Migration (Interactive — Easiest)
Simply run `./migrate` with no arguments to pick a `.csv` file in the current directory interactively (auto-detects playlist name from the filename):
```bash
./migrate
```

### 4. Or Run Directly from CLI
```bash
# Dry-run test on first 10 tracks (no changes to Qobuz)
./migrate Liked_Songs.csv -d -l 10

# Full migration (playlist name auto-derived from CSV filename)
./migrate Liked_Songs.csv

# Custom playlist name + also add to Qobuz Favorites
./migrate Liked_Songs.csv -n "Spotify Liked Songs" -f
```

---

## CLI Options

| Flag | Description |
| --- | --- |
| `-n`, `--playlist-name NAME` | Name of the new Qobuz playlist (default: derived from CSV filename) |
| `--playlist-id ID` | Append to an existing Qobuz playlist ID (skips duplicates) |
| `-f`, `--also-favorite` | Also add matched tracks to Qobuz Favorites |
| `-p`, `--public` | Make the created playlist public (default: private) |
| `-r`, `--reverse` | Reverse track order (oldest-first) |
| `-d`, `--dry-run` | Match tracks and write CSV reports without modifying Qobuz |
| `--skip-review` | Exclude borderline `needs_review` fuzzy matches from the playlist |
| `--min-score FLOAT` | Minimum fuzzy match score `0.0–1.0` (default: `0.78`) |
| `--delay FLOAT` | Delay in seconds between Qobuz API requests (default: `0.25`) |
| `-l`, `--limit N` | Process only the first `N` tracks |
| `--no-cache` | Ignore `.s2q_cache.json` and re-search all tracks |

---

## Running Tests
```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

---

## Disclaimer
This is a personal and educational utility built for migrating your own music library. It is **not affiliated with, endorsed by, or sponsored by Spotify or Qobuz**.

## License
[MIT](LICENSE)
