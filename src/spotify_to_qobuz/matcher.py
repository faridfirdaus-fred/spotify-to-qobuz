"""Two-tier track matching engine: exact ISRC (prefer Hi-Res) + scored fuzzy fallback."""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from typing import Protocol

from .models import MatchResult, QobuzTrack, SpotifyTrack

# Noise patterns stripped for cleaner search queries (NOT stripped when checking version mismatches)
_FEAT_PAREN_RE = re.compile(
    r"\s*[\(\[]\s*(?:feat\.?|ft\.?|featuring|with)\s+[^\)\]]+[\)\]]", re.IGNORECASE
)
_FEAT_INLINE_RE = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s+.+$", re.IGNORECASE)
_REMASTER_RE = re.compile(
    r"\s*(?:-\s*(?:\d{4}\s+)?(?:remaster(?:ed)?(?:\s+version)?|mono|stereo|single\s+version|album\s+version|radio\s+edit)|"
    r"[\(\[]\s*(?:\d{4}\s+)?(?:remaster(?:ed)?(?:\s+version)?|deluxe(?:\s+edition)?|explicit|clean)\s*[\)\]])",
    re.IGNORECASE,
)
_NON_ALNUM_RE = re.compile(r"[^\w\s]+", re.UNICODE)
_MULTI_SPACE_RE = re.compile(r"\s+")

# Version keywords where mismatch between source and candidate should be penalized
_VERSION_TAGS = (
    "live",
    "acoustic",
    "remix",
    "instrumental",
    "karaoke",
    "a cappella",
    "acappella",
    "sped up",
    "slowed",
    "reverb",
    "demo",
    "orchestral",
    "unplugged",
    "8-bit",
    "lofi",
    "lo-fi",
)


class SearchClient(Protocol):
    def search_tracks(self, query: str, *, limit: int = 15) -> list[QobuzTrack]: ...


def normalize_text(text: str) -> str:
    """Lowercase, fold accents, remove punctuation, and collapse whitespace."""
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    lowered = stripped.lower().replace("&", " and ")
    cleaned = _NON_ALNUM_RE.sub(" ", lowered)
    return _MULTI_SPACE_RE.sub(" ", cleaned).strip()


def clean_title_for_search(title: str) -> str:
    """Remove feat/remaster clutter to improve Qobuz search recall."""
    s = _FEAT_PAREN_RE.sub("", title)
    s = _REMASTER_RE.sub("", s)
    s = _FEAT_INLINE_RE.sub("", s)
    return _MULTI_SPACE_RE.sub(" ", s).strip() or title.strip()


def string_similarity(a: str, b: str) -> float:
    """Combine SequenceMatcher ratio and token overlap for music titles/artists."""
    na, nb = normalize_text(a), normalize_text(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    seq = SequenceMatcher(None, na, nb).ratio()
    tokens_a = set(na.split())
    tokens_b = set(nb.split())
    union = tokens_a | tokens_b
    jaccard = len(tokens_a & tokens_b) / len(union) if union else 0.0
    return 0.65 * seq + 0.35 * jaccard


def _extract_version_tags(text: str) -> set[str]:
    norm = f" {normalize_text(text)} "
    found: set[str] = set()
    for tag in _VERSION_TAGS:
        norm_tag = f" {normalize_text(tag)} "
        if norm_tag in norm:
            found.add(tag)
    return found


def _duration_score(spotify_sec: float | None, qobuz_sec: int | None) -> float:
    if spotify_sec is None or qobuz_sec is None:
        return 0.75  # neutral when duration metadata is missing
    diff = abs(spotify_sec - qobuz_sec)
    if diff <= 3.0:
        return 1.0
    if diff <= 7.0:
        return 0.75
    if diff <= 15.0:
        return 0.35
    return 0.0


def _quality_rank_key(track: QobuzTrack, album_sim: float = 0.0) -> tuple[int, int, int, float, float]:
    """Higher tuple = better release (streamable first, then Hi-Res bit-depth/rate, then album match)."""
    return (
        1 if track.streamable else 0,
        1 if (track.hires_streamable or track.hires) else 0,
        track.maximum_bit_depth,
        track.maximum_sampling_rate,
        round(album_sim, 2),
    )


def score_candidate(spotify: SpotifyTrack, candidate: QobuzTrack) -> tuple[float, str]:
    """Compute fuzzy match score in [0.0, 1.0] and a short diagnostic reason."""
    raw_title_sim = string_similarity(spotify.title, candidate.full_title)
    clean_title_sim = string_similarity(
        clean_title_for_search(spotify.title),
        clean_title_for_search(candidate.title),
    )
    title_sim = max(raw_title_sim, clean_title_sim)

    # Compare against primary artist AND combined artists
    artist_sims = [
        string_similarity(spotify.primary_artist, candidate.artist),
        string_similarity(spotify.artists_display, candidate.artist),
    ]
    # Also check if primary artist is cleanly contained in Qobuz performer string
    norm_primary = normalize_text(spotify.primary_artist)
    norm_cand_artist = normalize_text(candidate.artist)
    if norm_primary and norm_cand_artist and (
        norm_primary in norm_cand_artist or norm_cand_artist in norm_primary
    ):
        artist_sims.append(0.92)
    artist_sim = max(artist_sims)

    dur_sim = _duration_score(spotify.duration_sec, candidate.duration_sec)
    album_sim = string_similarity(spotify.album, candidate.album) if spotify.album else 0.0

    # Penalize studio vs live/remix/karaoke mismatch
    src_tags = _extract_version_tags(spotify.title)
    cand_tags = _extract_version_tags(candidate.full_title)
    version_mismatch = src_tags.symmetric_difference(cand_tags)
    version_penalty = 0.25 if version_mismatch else 0.0

    # Penalize unstreamable tracks so streamable equivalents win
    streamable_penalty = 0.0 if candidate.streamable else 0.15

    raw_score = (
        0.45 * title_sim
        + 0.35 * artist_sim
        + 0.20 * dur_sim
        + (0.05 * album_sim)
        - version_penalty
        - streamable_penalty
    )
    score = max(0.0, min(1.0, raw_score))
    reason = f"title={title_sim:.2f}, artist={artist_sim:.2f}, dur={dur_sim:.2f}"
    if version_mismatch:
        reason += f", version_diff={','.join(sorted(version_mismatch))}"
    if not candidate.streamable:
        reason += ", not_streamable"
    return score, reason


def build_search_queries(track: SpotifyTrack) -> list[str]:
    """Generate up to 3 progressive search queries from cleanest to broadest."""
    clean_t = clean_title_for_search(track.title)
    queries: list[str] = []

    def _add(q: str) -> None:
        q = _MULTI_SPACE_RE.sub(" ", q).strip()
        if q and q not in queries:
            queries.append(q)

    _add(f"{clean_t} {track.primary_artist}")
    _add(f"{track.title} {track.primary_artist}")
    if track.album:
        _add(f"{clean_t} {clean_title_for_search(track.album)}")
    return queries


def match_track(
    client: SearchClient,
    track: SpotifyTrack,
    *,
    min_score: float = 0.78,
    review_threshold: float = 0.88,
    search_limit: int = 15,
) -> MatchResult:
    """Match a single SpotifyTrack against Qobuz using ISRC first, then fuzzy scoring."""
    queries = build_search_queries(track)
    best_fuzzy: tuple[float, tuple[int, int, int, float, float], QobuzTrack, str, str] | None = None
    seen_ids: set[int] = set()

    for query in queries:
        candidates = client.search_tracks(query, limit=search_limit)
        if not candidates:
            continue

        # Tier 1: Exact ISRC match (prefer streamable & highest Hi-Res quality)
        if track.isrc:
            isrc_hits = [c for c in candidates if c.isrc and c.isrc == track.isrc]
            if isrc_hits:
                best_isrc = max(
                    isrc_hits,
                    key=lambda c: _quality_rank_key(
                        c, string_similarity(track.album, c.album) if track.album else 0.0
                    ),
                )
                return MatchResult(
                    status="matched_isrc",
                    score=1.0,
                    query_used=query,
                    qobuz_track=best_isrc,
                    reason=f"exact ISRC {track.isrc} ({len(isrc_hits)} release(s))",
                )

        # Tier 2: Scored fuzzy matching
        for cand in candidates:
            if cand.id in seen_ids:
                continue
            seen_ids.add(cand.id)
            score, reason = score_candidate(track, cand)
            album_sim = string_similarity(track.album, cand.album) if track.album else 0.0
            qkey = _quality_rank_key(cand, album_sim)

            if best_fuzzy is None:
                best_fuzzy = (score, qkey, cand, reason, query)
            else:
                prev_score, prev_qkey, _, _, _ = best_fuzzy
                # If scores are nearly tied (within 0.02), prefer streamable / higher Hi-Res quality
                if score > prev_score + 0.02 or (
                    abs(score - prev_score) <= 0.02 and qkey > prev_qkey
                ):
                    best_fuzzy = (score, qkey, cand, reason, query)

        # Early stop if we already have a high-confidence fuzzy match
        if best_fuzzy and best_fuzzy[0] >= review_threshold:
            break

    if best_fuzzy and best_fuzzy[0] >= min_score:
        score, _, cand, reason, query = best_fuzzy
        status = "matched_fuzzy" if score >= review_threshold else "needs_review"
        return MatchResult(
            status=status,
            score=score,
            query_used=query,
            qobuz_track=cand,
            reason=reason,
        )

    last_reason = (
        f"best candidate below threshold ({best_fuzzy[0]:.2f}: {best_fuzzy[2].full_title} - {best_fuzzy[2].artist})"
        if best_fuzzy
        else "no Qobuz search results"
    )
    return MatchResult(
        status="not_found",
        score=best_fuzzy[0] if best_fuzzy else 0.0,
        query_used=queries[0] if queries else "",
        qobuz_track=None,
        reason=last_reason,
    )
