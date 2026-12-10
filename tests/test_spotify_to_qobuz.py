"""Unit tests for spotify_to_qobuz."""

from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from spotify_to_qobuz import cli
from spotify_to_qobuz.cache import MatchCache
from spotify_to_qobuz.csv_parser import load_exportify_csv
from spotify_to_qobuz.matcher import clean_title_for_search, match_track
from spotify_to_qobuz.models import MatchResult, QobuzTrack, SpotifyTrack
from spotify_to_qobuz.reporter import write_reports


class FakeQobuzClient:
    def __init__(self, responses: dict[str, list[QobuzTrack]] | None = None) -> None:
        self.responses = responses or {}
        self.queries: list[str] = []
        self.created_playlists: list[dict[str, object]] = []
        self.added_batches: list[tuple[int, list[int]]] = []

    def verify_auth(self) -> dict[str, object]:
        return {"playlists": {"items": []}}

    def search_tracks(self, query: str, *, limit: int = 15) -> list[QobuzTrack]:
        self.queries.append(query)
        return self.responses.get(query, [])

    def create_playlist(
        self,
        name: str,
        *,
        description: str = "",
        is_public: bool = False,
        is_collaborative: bool = False,
    ) -> dict[str, object]:
        self.created_playlists.append({"name": name, "description": description, "public": is_public})
        return {"id": 999001, "name": name}

    def add_tracks_to_playlist(
        self,
        playlist_id: int,
        track_ids: list[int],
        *,
        batch_size: int = 30,
        no_duplicate: bool = True,
    ) -> int:
        self.added_batches.append((playlist_id, list(track_ids)))
        return len(track_ids)


class TestCSVParser(unittest.TestCase):
    def test_parses_exportify_csv_with_bom_and_order(self) -> None:
        csv_text = (
            "\ufeffTrack URI,Track Name,Artist Name(s),Album Name,Duration (ms),ISRC,Added At\n"
            "spotify:track:1,Get Lucky (feat. Pharrell Williams),Daft Punk;Pharrell Williams,Random Access Memories,369626,USQX91300108,2024-01-02T00:00:00Z\n"
            "spotify:track:2,Bohemian Rhapsody - Remastered 2011,Queen,A Night at the Opera,354320,GBUM71029604,2023-05-01T00:00:00Z\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "liked.csv"
            p.write_text(csv_text, encoding="utf-8")

            tracks = load_exportify_csv(p)
            self.assertEqual(len(tracks), 2)
            self.assertEqual(tracks[0].title, "Get Lucky (feat. Pharrell Williams)")
            self.assertEqual(tracks[0].artists, ("Daft Punk", "Pharrell Williams"))
            self.assertEqual(tracks[0].isrc, "USQX91300108")
            self.assertEqual(tracks[0].duration_ms, 369626)

            rev = load_exportify_csv(p, reverse=True)
            self.assertEqual(rev[0].title, "Bohemian Rhapsody - Remastered 2011")

    def test_invalid_headers_raise_value_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bad.csv"
            p.write_text("col_a,col_b\n1,2\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_exportify_csv(p)


class TestMatcher(unittest.TestCase):
    def test_clean_title_for_search(self) -> None:
        self.assertEqual(
            clean_title_for_search("Get Lucky (feat. Pharrell Williams) - 2013 Remaster"),
            "Get Lucky",
        )

    def test_exact_isrc_prefers_streamable_hires(self) -> None:
        sp = SpotifyTrack(
            index=1,
            title="Get Lucky (feat. Pharrell Williams)",
            artists=("Daft Punk", "Pharrell Williams"),
            album="Random Access Memories",
            duration_ms=369000,
            isrc="USQX91300108",
        )
        candidates = [
            QobuzTrack(
                id=101,
                title="Get Lucky",
                artist="Daft Punk",
                album="Random Access Memories",
                duration_sec=369,
                isrc="USQX91300108",
                streamable=True,
                hires=False,
                maximum_bit_depth=16,
                maximum_sampling_rate=44.1,
            ),
            QobuzTrack(
                id=102,
                title="Get Lucky",
                artist="Daft Punk",
                album="Random Access Memories",
                duration_sec=369,
                isrc="USQX91300108",
                streamable=True,
                hires=True,
                hires_streamable=True,
                maximum_bit_depth=24,
                maximum_sampling_rate=88.2,
            ),
            QobuzTrack(
                id=103,
                title="Get Lucky",
                artist="Daft Punk",
                album="Random Access Memories",
                duration_sec=369,
                isrc="USQX91300108",
                streamable=False,
                hires=True,
                maximum_bit_depth=24,
                maximum_sampling_rate=192.0,
            ),
        ]
        client = FakeQobuzClient({"Get Lucky Daft Punk": candidates})
        res = match_track(client, sp)
        self.assertEqual(res.status, "matched_isrc")
        self.assertIsNotNone(res.qobuz_track)
        assert res.qobuz_track is not None
        self.assertEqual(res.qobuz_track.id, 102)

    def test_fuzzy_fallback_avoids_live_or_karaoke_mismatch(self) -> None:
        sp = SpotifyTrack(
            index=2,
            title="Yellow",
            artists=("Coldplay",),
            album="Parachutes",
            duration_ms=266000,
            isrc=None,
        )
        candidates = [
            QobuzTrack(
                id=201,
                title="Yellow",
                version="Live in Buenos Aires",
                artist="Coldplay",
                album="Live in Buenos Aires",
                duration_sec=270,
                streamable=True,
            ),
            QobuzTrack(
                id=202,
                title="Yellow",
                artist="Coldplay",
                album="Parachutes",
                duration_sec=267,
                streamable=True,
            ),
        ]
        client = FakeQobuzClient({"Yellow Coldplay": candidates})
        res = match_track(client, sp)
        self.assertEqual(res.status, "matched_fuzzy")
        assert res.qobuz_track is not None
        self.assertEqual(res.qobuz_track.id, 202)

    def test_not_found_when_no_results(self) -> None:
        sp = SpotifyTrack(index=3, title="Nonexistent Song", artists=("Unknown",), album="None")
        client = FakeQobuzClient({})
        res = match_track(client, sp)
        self.assertEqual(res.status, "not_found")
        self.assertIsNone(res.qobuz_track)


class TestCacheAndReports(unittest.TestCase):
    def test_cache_roundtrip_and_reports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache_path = Path(tmp) / "cache.json"
            cache = MatchCache(cache_path)
            sp = SpotifyTrack(index=1, title="Time", artists=("Pink Floyd",), album="DSOTM", isrc="GBAYE0601498")
            qt = QobuzTrack(id=555, title="Time", artist="Pink Floyd", album="DSOTM", isrc="GBAYE0601498", hires=True, maximum_bit_depth=24, maximum_sampling_rate=96.0)
            res = MatchResult(status="matched_isrc", score=1.0, qobuz_track=qt, reason="exact ISRC")
            cache.set(sp.cache_key, res)
            cache.save()

            reloaded = MatchCache(cache_path)
            loaded = reloaded.get(sp.cache_key)
            self.assertIsNotNone(loaded)
            assert loaded is not None and loaded.qobuz_track is not None
            self.assertEqual(loaded.qobuz_track.id, 555)

            miss = SpotifyTrack(index=2, title="Missing", artists=("Nobody",), album="X")
            miss_res = MatchResult(status="not_found", score=0.0, reason="no results")
            full_p, unmatched_p = write_reports([(sp, res), (miss, miss_res)], Path(tmp) / "reports")

            with full_p.open("r", encoding="utf-8-sig") as f:
                full_rows = list(csv.DictReader(f))
            with unmatched_p.open("r", encoding="utf-8-sig") as f:
                unmatched_rows = list(csv.DictReader(f))

            self.assertEqual(len(full_rows), 2)
            self.assertEqual(len(unmatched_rows), 1)
            self.assertEqual(unmatched_rows[0]["spotify_title"], "Missing")


class TestCLIFlow(unittest.TestCase):
    def test_cli_end_to_end_creates_playlist(self) -> None:
        csv_text = (
            "Track URI,Track Name,Artist Name(s),Album Name,Duration (ms),ISRC,Added At\n"
            "spotify:track:1,Time,Pink Floyd,The Dark Side of the Moon,413000,GBAYE0601498,2024-01-01\n"
        )
        fake = FakeQobuzClient(
            {
                "Time Pink Floyd": [
                    QobuzTrack(
                        id=777,
                        title="Time",
                        artist="Pink Floyd",
                        album="The Dark Side of the Moon",
                        duration_sec=413,
                        isrc="GBAYE0601498",
                        streamable=True,
                        hires=True,
                        maximum_bit_depth=24,
                        maximum_sampling_rate=96.0,
                    )
                ]
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "liked.csv"
            csv_path.write_text(csv_text, encoding="utf-8")
            cache_path = Path(tmp) / "cache.json"
            report_dir = Path(tmp) / "reports"

            with patch.object(cli, "QobuzClient", return_value=fake):
                rc = cli.main(
                    [
                        str(csv_path),
                        "--token",
                        "dummy-token",
                        "--app-id",
                        "123456789",
                        "--playlist-name",
                        "My Migrated Likes",
                        "--cache",
                        str(cache_path),
                        "--report-dir",
                        str(report_dir),
                    ]
                )
            self.assertEqual(rc, 0)
            self.assertEqual(len(fake.created_playlists), 1)
            self.assertEqual(fake.created_playlists[0]["name"], "My Migrated Likes")
            self.assertEqual(fake.added_batches, [(999001, [777])])
            self.assertTrue((report_dir / "migration_report.csv").is_file())

    def test_derive_playlist_name_and_auto_default(self) -> None:
        self.assertEqual(cli.derive_playlist_name("Liked_Songs.csv"), "Liked Songs")
        self.assertEqual(
            cli.derive_playlist_name("Instrumental_Studying_🎻_(softno_lyrics).csv"),
            "Instrumental Studying 🎻 (softno lyrics)",
        )
        self.assertEqual(cli.derive_playlist_name("___  ___.csv"), "Spotify Playlist")

        csv_text = (
            "Track URI,Track Name,Artist Name(s),Album Name,Duration (ms),ISRC,Added At\n"
            "spotify:track:1,Time,Pink Floyd,The Dark Side of the Moon,413000,GBAYE0601498,2024-01-01\n"
        )
        fake = FakeQobuzClient(
            {
                "Time Pink Floyd": [
                    QobuzTrack(
                        id=777,
                        title="Time",
                        artist="Pink Floyd",
                        album="The Dark Side of the Moon",
                        duration_sec=413,
                        isrc="GBAYE0601498",
                        streamable=True,
                    )
                ]
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "Chill_Vibes_2026.csv"
            csv_path.write_text(csv_text, encoding="utf-8")
            with patch.object(cli, "QobuzClient", return_value=fake):
                rc = cli.main(
                    [
                        str(csv_path),
                        "--token",
                        "dummy-token",
                        "--app-id",
                        "123456789",
                        "--cache",
                        str(Path(tmp) / "cache.json"),
                        "--report-dir",
                        str(Path(tmp) / "reports"),
                    ]
                )
            self.assertEqual(rc, 0)
            self.assertEqual(fake.created_playlists[0]["name"], "Chill Vibes 2026")

    def test_short_flags_parsing(self) -> None:
        args = cli.build_parser().parse_args(
            ["my.csv", "-n", "Custom Name", "-d", "-f", "-p", "-r", "-l", "5"]
        )
        self.assertEqual(args.csv_file, "my.csv")
        self.assertEqual(args.playlist_name, "Custom Name")
        self.assertTrue(args.dry_run)
        self.assertTrue(args.also_favorite)
        self.assertTrue(args.public)
        self.assertTrue(args.reverse)
        self.assertEqual(args.limit, 5)

    def test_interactive_mode_selects_csv_and_runs_dry_run(self) -> None:
        csv_text = (
            "Track URI,Track Name,Artist Name(s),Album Name,Duration (ms),ISRC,Added At\n"
            "spotify:track:1,Time,Pink Floyd,The Dark Side of the Moon,413000,GBAYE0601498,2024-01-01\n"
        )
        fake = FakeQobuzClient(
            {
                "Time Pink Floyd": [
                    QobuzTrack(
                        id=777,
                        title="Time",
                        artist="Pink Floyd",
                        album="The Dark Side of the Moon",
                        duration_sec=413,
                        isrc="GBAYE0601498",
                        streamable=True,
                    )
                ]
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "Focus_Music.csv"
            csv_path.write_text(csv_text, encoding="utf-8")

            # Inputs: default CSV [1], default playlist name, mode [2] dry-run
            with (
                patch.object(cli, "discover_csv_files", return_value=[csv_path]),
                patch("builtins.input", side_effect=["", "", "2"]),
                patch.object(cli, "QobuzClient", return_value=fake),
            ):
                rc = cli.main(
                    [
                        "--token",
                        "dummy-token",
                        "--app-id",
                        "123456789",
                        "--cache",
                        str(Path(tmp) / "cache.json"),
                        "--report-dir",
                        str(Path(tmp) / "reports"),
                    ]
                )
            self.assertEqual(rc, 0)
            self.assertEqual(fake.created_playlists, [])

    def test_interactive_mode_no_csv_returns_error(self) -> None:
        with patch.object(cli, "discover_csv_files", return_value=[]):
            rc = cli.main([])
        self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
