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

### 3. Dry-Run Test (Recommended)
Test on the first 10 tracks without modifying your Qobuz account:
```bash
PYTHONPATH=src python3 -m spotify_to_qobuz Liked_Songs.csv --limit 10 --dry-run
```

### 4. Run Full Migration
Migrate all tracks into a Qobuz playlist (and optionally Favorites):
```bash
# Playlist only
PYTHONPATH=src python3 -m spotify_to_qobuz Liked_Songs.csv --playlist-name "Spotify Liked Songs"

# Playlist + Qobuz Favorites
PYTHONPATH=src python3 -m spotify_to_qobuz Liked_Songs.csv --playlist-name "Spotify Liked Songs" --also-favorite
```

---

## CLI Options

| Flag | Description |
| --- | --- |
| `--playlist-name NAME` | Name of the new Qobuz playlist (default: `"Spotify Liked Songs"`) |
| `--playlist-id ID` | Append to an existing Qobuz playlist ID (skips duplicates) |
| `--also-favorite` | Also add matched tracks to Qobuz Favorites |
| `--public` | Make the created playlist public (default: private) |
| `--reverse` | Reverse track order (oldest-first) |
| `--dry-run` | Match tracks and write CSV reports without modifying Qobuz |
| `--skip-review` | Exclude borderline `needs_review` fuzzy matches from the playlist |
| `--min-score FLOAT` | Minimum fuzzy match score `0.0–1.0` (default: `0.78`) |
| `--delay FLOAT` | Delay in seconds between Qobuz API requests (default: `0.25`) |
| `--limit N` | Process only the first `N` tracks |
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
