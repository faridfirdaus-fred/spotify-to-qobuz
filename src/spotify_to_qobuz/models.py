"""Data models for Spotify tracks, Qobuz tracks, and match results."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class SpotifyTrack:
    index: int
    title: str
    artists: tuple[str, ...]
    album: str
    duration_ms: int | None = None
    isrc: str | None = None
    uri: str | None = None
    added_at: str | None = None

    @property
    def primary_artist(self) -> str:
        return self.artists[0] if self.artists else ""

    @property
    def artists_display(self) -> str:
        return ", ".join(self.artists)

    @property
    def duration_sec(self) -> float | None:
        if self.duration_ms is None:
            return None
        return self.duration_ms / 1000.0

    @property
    def cache_key(self) -> str:
        if self.uri:
            return f"uri:{self.uri}"
        if self.isrc:
            return f"isrc:{self.isrc}"
        return f"meta:{self.primary_artist.lower()}|{self.title.lower()}|{self.album.lower()}"


@dataclass(frozen=True)
class QobuzTrack:
    id: int
    title: str
    artist: str
    album: str
    duration_sec: int | None = None
    isrc: str | None = None
    version: str | None = None
    streamable: bool = True
    hires: bool = False
    hires_streamable: bool = False
    maximum_bit_depth: int = 16
    maximum_sampling_rate: float = 44.1

    @property
    def full_title(self) -> str:
        if self.version and self.version.lower() not in self.title.lower():
            return f"{self.title} ({self.version})"
        return self.title

    @property
    def quality_label(self) -> str:
        rate = (
            f"{int(self.maximum_sampling_rate)}"
            if float(self.maximum_sampling_rate).is_integer()
            else f"{self.maximum_sampling_rate:g}"
        )
        prefix = "Hi-Res " if (self.hires or self.maximum_bit_depth > 16) else ""
        return f"{prefix}{self.maximum_bit_depth}-bit/{rate}kHz"

    @property
    def url(self) -> str:
        return f"https://open.qobuz.com/track/{self.id}"

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> QobuzTrack:
        album_obj = data.get("album") or {}
        performer_obj = data.get("performer") or {}
        album_artist_obj = album_obj.get("artist") or {}
        artist = performer_obj.get("name") or album_artist_obj.get("name") or ""
        raw_isrc = data.get("isrc")
        isrc = normalize_isrc(raw_isrc) if isinstance(raw_isrc, str) else None
        return cls(
            id=int(data["id"]),
            title=str(data.get("title") or "").strip(),
            artist=str(artist).strip(),
            album=str(album_obj.get("title") or "").strip(),
            duration_sec=int(data["duration"]) if data.get("duration") is not None else None,
            isrc=isrc,
            version=(str(data["version"]).strip() if data.get("version") else None),
            streamable=bool(data.get("streamable", True)),
            hires=bool(data.get("hires", False)),
            hires_streamable=bool(data.get("hires_streamable", False)),
            maximum_bit_depth=int(data.get("maximum_bit_depth") or 16),
            maximum_sampling_rate=float(data.get("maximum_sampling_rate") or 44.1),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> QobuzTrack:
        return cls(**data)


@dataclass(frozen=True)
class MatchResult:
    status: str  # "matched_isrc" | "matched_fuzzy" | "needs_review" | "not_found"
    score: float
    query_used: str = ""
    qobuz_track: QobuzTrack | None = None
    reason: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def matched(self) -> bool:
        return self.qobuz_track is not None and self.status in {
            "matched_isrc",
            "matched_fuzzy",
            "needs_review",
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "score": round(self.score, 4),
            "query_used": self.query_used,
            "qobuz_track": self.qobuz_track.to_dict() if self.qobuz_track else None,
            "reason": self.reason,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MatchResult:
        qt = QobuzTrack.from_dict(data["qobuz_track"]) if data.get("qobuz_track") else None
        return cls(
            status=data["status"],
            score=float(data.get("score", 0.0)),
            query_used=str(data.get("query_used", "")),
            qobuz_track=qt,
            reason=str(data.get("reason", "")),
        )


def normalize_isrc(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = "".join(ch for ch in raw.strip().upper() if ch.isalnum())
    return cleaned if len(cleaned) == 12 else None
