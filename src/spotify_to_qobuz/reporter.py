"""CSV report generation for full results and unmatched/needs-review tracks."""

from __future__ import annotations

import csv
from pathlib import Path

from .models import MatchResult, SpotifyTrack

REPORT_COLUMNS = [
    "index",
    "status",
    "score",
    "spotify_title",
    "spotify_artists",
    "spotify_album",
    "spotify_isrc",
    "spotify_duration_sec",
    "spotify_added_at",
    "qobuz_id",
    "qobuz_title",
    "qobuz_artist",
    "qobuz_album",
    "qobuz_isrc",
    "qobuz_quality",
    "qobuz_streamable",
    "qobuz_url",
    "reason",
]


def _row_for(track: SpotifyTrack, result: MatchResult) -> dict[str, object]:
    qt = result.qobuz_track
    return {
        "index": track.index,
        "status": result.status,
        "score": f"{result.score:.2f}",
        "spotify_title": track.title,
        "spotify_artists": track.artists_display,
        "spotify_album": track.album,
        "spotify_isrc": track.isrc or "",
        "spotify_duration_sec": (
            f"{track.duration_sec:.1f}" if track.duration_sec is not None else ""
        ),
        "spotify_added_at": track.added_at or "",
        "qobuz_id": qt.id if qt else "",
        "qobuz_title": qt.full_title if qt else "",
        "qobuz_artist": qt.artist if qt else "",
        "qobuz_album": qt.album if qt else "",
        "qobuz_isrc": (qt.isrc or "") if qt else "",
        "qobuz_quality": qt.quality_label if qt else "",
        "qobuz_streamable": qt.streamable if qt else "",
        "qobuz_url": qt.url if qt else "",
        "reason": result.reason,
    }


def write_reports(
    pairs: list[tuple[SpotifyTrack, MatchResult]],
    report_dir: str | Path,
) -> tuple[Path, Path]:
    """Write migration_report.csv and unmatched.csv into report_dir."""
    out_dir = Path(report_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    full_path = out_dir / "migration_report.csv"
    unmatched_path = out_dir / "unmatched.csv"

    with full_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=REPORT_COLUMNS)
        writer.writeheader()
        for track, result in pairs:
            writer.writerow(_row_for(track, result))

    review_or_missing = [
        (t, r) for t, r in pairs if r.status in ("not_found", "needs_review")
    ]
    with unmatched_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=REPORT_COLUMNS)
        writer.writeheader()
        for track, result in review_or_missing:
            writer.writerow(_row_for(track, result))

    return full_path, unmatched_path
