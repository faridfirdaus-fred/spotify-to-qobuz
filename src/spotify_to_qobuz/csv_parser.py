"""Exportify (and generic Spotify) CSV parser."""

from __future__ import annotations

import csv
from pathlib import Path

from .models import SpotifyTrack, normalize_isrc

# Flexible column aliases across Exportify versions & similar CSV exporters
_TITLE_COLS = ("track name", "title", "song", "name")
_ARTIST_COLS = ("artist name(s)", "artist names", "artist name", "artist", "artists")
_ALBUM_COLS = ("album name", "album")
_DURATION_MS_COLS = ("duration (ms)", "track duration (ms)", "duration_ms")
_DURATION_SEC_COLS = ("duration (s)", "duration_sec", "duration")
_ISRC_COLS = ("isrc", "track isrc")
_URI_COLS = ("track uri", "spotify uri", "uri", "track id")
_ADDED_AT_COLS = ("added at", "added_at", "date added")


def _find_col(header_map: dict[str, str], candidates: tuple[str, ...]) -> str | None:
    for cand in candidates:
        if cand in header_map:
            return header_map[cand]
    return None


def _split_artists(raw: str) -> tuple[str, ...]:
    raw = raw.strip()
    if not raw:
        return ()
    # Exportify uses ';' for multiple artists (to avoid splitting "Tyler, The Creator")
    if ";" in raw:
        parts = [p.strip() for p in raw.split(";") if p.strip()]
        return tuple(parts)
    # Fallback for exporters using ", " (avoid breaking single artist with comma if uncommon)
    if ", " in raw:
        parts = [p.strip() for p in raw.split(", ") if p.strip()]
        return tuple(parts)
    return (raw,)


def _parse_int(raw: str | None) -> int | None:
    if not raw:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    try:
        return int(float(cleaned))
    except ValueError:
        return None


def _parse_duration_ms(row: dict[str, str], ms_col: str | None, sec_col: str | None) -> int | None:
    if ms_col:
        val = _parse_int(row.get(ms_col))
        if val is not None and val > 0:
            return val
    if sec_col:
        raw = (row.get(sec_col) or "").strip()
        if ":" in raw:
            parts = raw.split(":")
            try:
                if len(parts) == 2:
                    return (int(parts[0]) * 60 + int(parts[1])) * 1000
                if len(parts) == 3:
                    return (int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])) * 1000
            except ValueError:
                return None
        val = _parse_int(raw)
        if val is not None and val > 0:
            # Heuristic: > 10000 is probably already ms
            return val if val > 10000 else val * 1000
    return None


def load_exportify_csv(path: str | Path, *, reverse: bool = False) -> list[SpotifyTrack]:
    """Load tracks from an Exportify CSV file.

    Args:
        path: Path to the CSV file.
        reverse: If True, reverses track order (e.g., oldest-first instead of newest-first).
    """
    csv_path = Path(path)
    if not csv_path.is_file():
        raise FileNotFoundError(f"CSV file tidak ditemukan: {csv_path}")

    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            raise ValueError(f"CSV file kosong atau tidak memiliki header: {csv_path}")

        header_map = {h.strip().lower(): h for h in reader.fieldnames if h}
        title_col = _find_col(header_map, _TITLE_COLS)
        artist_col = _find_col(header_map, _ARTIST_COLS)
        if not title_col or not artist_col:
            raise ValueError(
                "Header CSV tidak dikenali. Pastikan file berasal dari Exportify "
                f"(ditemukan kolom: {', '.join(reader.fieldnames)})"
            )

        album_col = _find_col(header_map, _ALBUM_COLS)
        dur_ms_col = _find_col(header_map, _DURATION_MS_COLS)
        dur_sec_col = _find_col(header_map, _DURATION_SEC_COLS)
        isrc_col = _find_col(header_map, _ISRC_COLS)
        uri_col = _find_col(header_map, _URI_COLS)
        added_col = _find_col(header_map, _ADDED_AT_COLS)

        tracks: list[SpotifyTrack] = []
        for idx, row in enumerate(reader, start=1):
            title = (row.get(title_col) or "").strip()
            artists = _split_artists(row.get(artist_col) or "")
            if not title or not artists:
                continue

            tracks.append(
                SpotifyTrack(
                    index=idx,
                    title=title,
                    artists=artists,
                    album=(row.get(album_col) or "").strip() if album_col else "",
                    duration_ms=_parse_duration_ms(row, dur_ms_col, dur_sec_col),
                    isrc=normalize_isrc(row.get(isrc_col)) if isrc_col else None,
                    uri=((row.get(uri_col) or "").strip() or None) if uri_col else None,
                    added_at=((row.get(added_col) or "").strip() or None) if added_col else None,
                )
            )

    if reverse:
        tracks.reverse()
    return tracks
