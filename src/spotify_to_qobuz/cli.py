"""Command-line interface for spotify-to-qobuz."""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
from collections import Counter
from pathlib import Path

from . import __version__
from .cache import MatchCache
from .csv_parser import load_exportify_csv
from .matcher import match_track
from .models import MatchResult, SpotifyTrack
from .qobuz_client import QobuzAPIError, QobuzAuthError, QobuzClient, fetch_web_app_id
from .reporter import write_reports


def _supports_color() -> bool:
    return sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def _c(code: str, text: str) -> str:
    if not _supports_color():
        return text
    return f"\033[{code}m{text}\033[0m"


def load_dotenv(path: str | Path = ".env") -> None:
    """Minimal .env loader (does not overwrite existing environment variables)."""
    env_path = Path(path)
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def derive_playlist_name(csv_path: str | Path) -> str:
    """Derive a clean Qobuz playlist name from an Exportify CSV filename."""
    stem = Path(csv_path).stem
    cleaned = re.sub(r"\s+", " ", stem.replace("_", " ")).strip()
    return cleaned or "Spotify Playlist"


def discover_csv_files(directory: str | Path = ".") -> list[Path]:
    """Return *.csv files in directory sorted by modification time (newest first)."""
    base = Path(directory)
    files = [p for p in base.iterdir() if p.is_file() and p.suffix.lower() == ".csv"]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return files


def _count_csv_rows(path: Path) -> int | None:
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f)
            next(reader, None)  # skip header
            return sum(1 for row in reader if any(cell.strip() for cell in row))
    except OSError:
        return None


def _prompt_interactive(args: argparse.Namespace, directory: str | Path = ".") -> int | None:
    """Prompt the user to pick a CSV file and basic options when csv_file is omitted.

    Returns None to continue execution, or an integer exit code to abort.
    """
    csv_files = discover_csv_files(directory)
    if not csv_files:
        print(
            _c(
                "31",
                "Tidak ditemukan file .csv di folder ini.\n"
                "Letakkan file CSV hasil export dari exportify.net di folder ini, "
                "atau jalankan: ./migrate <path/ke/file.csv>",
            ),
            file=sys.stderr,
        )
        return 1

    print(_c("1", "File CSV ditemukan:"))
    for idx, path in enumerate(csv_files, start=1):
        row_count = _count_csv_rows(path)
        count_hint = f" ({row_count:,} lagu)" if row_count is not None else ""
        print(f"  [{idx}] {path.name}{_c('90', count_hint)}")

    try:
        while True:
            raw_choice = input(f"\nPilih file CSV [1]: ").strip()
            if not raw_choice:
                selected = csv_files[0]
                break
            if raw_choice.isdigit():
                num = int(raw_choice)
                if 1 <= num <= len(csv_files):
                    selected = csv_files[num - 1]
                    break
            print(_c("33", f"Masukkan angka antara 1 sampai {len(csv_files)}."))

        args.csv_file = str(selected)

        if args.playlist_id is None and args.playlist_name is None:
            default_name = derive_playlist_name(selected)
            raw_name = input(f"Nama playlist Qobuz [{default_name}]: ").strip()
            args.playlist_name = raw_name or default_name

        if not args.dry_run:
            while True:
                raw_mode = input("Mode: [1] Migrasi langsung  [2] Dry-run saja [1]: ").strip()
                if raw_mode in ("", "1"):
                    break
                if raw_mode == "2":
                    args.dry_run = True
                    break
                print(_c("33", "Pilih 1 atau 2."))

        if not args.dry_run and not args.also_favorite:
            raw_fav = input("Tambahkan juga ke Qobuz Favorites? (y/N): ").strip().lower()
            if raw_fav in {"y", "ya", "yes"}:
                args.also_favorite = True
    except (KeyboardInterrupt, EOFError):
        print(_c("33", "\nDibatalkan."))
        return 130

    print()
    return None


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="migrate",
        description=(
            "Pindahkan Spotify playlist / Liked Songs (Exportify CSV) ke Qobuz Playlist "
            "dengan ISRC exact match + Hi-Res preference + fuzzy fallback."
        ),
    )
    p.add_argument(
        "csv_file",
        nargs="?",
        default=None,
        help="Path ke file CSV hasil export dari Exportify. Kosongkan untuk memilih secara interaktif.",
    )
    p.add_argument(
        "-n",
        "--playlist-name",
        default=None,
        help="Nama playlist baru di Qobuz (default: otomatis dari nama file CSV).",
    )
    p.add_argument(
        "--playlist-description",
        default=None,
        help="Deskripsi playlist baru di Qobuz.",
    )
    p.add_argument(
        "--playlist-id",
        type=int,
        default=None,
        help="Tambahkan ke playlist Qobuz yang sudah ada (ID numerik) alih-alih membuat baru.",
    )
    p.add_argument(
        "-p",
        "--public",
        action="store_true",
        help="Buat playlist Qobuz sebagai public (default: private).",
    )
    p.add_argument(
        "-f",
        "--also-favorite",
        action="store_true",
        help="Selain masuk playlist, tambahkan juga ke Qobuz Favorites.",
    )
    p.add_argument(
        "-r",
        "--reverse",
        action="store_true",
        help="Balik urutan lagu (oldest-first alih-alih urutan asli CSV).",
    )
    p.add_argument(
        "-d",
        "--dry-run",
        action="store_true",
        help="Hanya cari & cocokkan lagu lalu buat laporan CSV tanpa membuat/mengubah playlist Qobuz.",
    )
    p.add_argument(
        "--skip-review",
        action="store_true",
        help="Jangan masukkan lagu berstatus needs_review (fuzzy borderline) ke playlist.",
    )
    p.add_argument(
        "--min-score",
        type=float,
        default=0.78,
        help="Skor minimum fuzzy match 0.0-1.0 (default: 0.78).",
    )
    p.add_argument(
        "--delay",
        type=float,
        default=0.25,
        help="Jeda antar request ke API Qobuz dalam detik (default: 0.25).",
    )
    p.add_argument(
        "-l",
        "--limit",
        type=int,
        default=None,
        help="Batasi hanya N lagu pertama (cocok untuk uji coba awal).",
    )
    p.add_argument(
        "--cache",
        default=".s2q_cache.json",
        help="Path file checkpoint cache untuk resume (default: .s2q_cache.json).",
    )
    p.add_argument(
        "--no-cache",
        action="store_true",
        help="Abaikan cache dan cari ulang semua lagu dari awal.",
    )
    p.add_argument(
        "--report-dir",
        default="reports",
        help="Folder output laporan CSV (default: reports).",
    )
    p.add_argument(
        "--token",
        default=None,
        help="Qobuz X-User-Auth-Token (default: baca dari env QOBUZ_USER_AUTH_TOKEN / .env).",
    )
    p.add_argument(
        "--app-id",
        default=None,
        help="Qobuz X-App-Id (default: baca dari env QOBUZ_APP_ID / .env, atau auto-detect).",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def _print_progress(idx: int, total: int, track: SpotifyTrack, res: MatchResult, from_cache: bool) -> None:
    tag_map = {
        "matched_isrc": _c("32", "ISRC  "),
        "matched_fuzzy": _c("36", "FUZZY "),
        "needs_review": _c("33", "REVIEW"),
        "not_found": _c("31", "MISS  "),
    }
    tag = tag_map.get(res.status, res.status)
    cached_hint = _c("90", " [cache]") if from_cache else ""
    qual = f" ({res.qobuz_track.quality_label})" if res.qobuz_track else ""
    print(f"[{idx:>{len(str(total))}}/{total}] {tag} {track.primary_artist} - {track.title}{qual}{cached_hint}")


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = build_parser().parse_args(argv)

    if args.csv_file is None:
        abort_rc = _prompt_interactive(args)
        if abort_rc is not None:
            return abort_rc

    if args.playlist_name is None:
        args.playlist_name = derive_playlist_name(args.csv_file)
    if args.playlist_description is None:
        args.playlist_description = f"Migrated from {args.playlist_name} via spotify-to-qobuz"

    # 1. Load Exportify CSV
    try:
        tracks = load_exportify_csv(args.csv_file, reverse=args.reverse)
    except (FileNotFoundError, ValueError) as exc:
        print(_c("31", f"Error CSV: {exc}"), file=sys.stderr)
        return 1

    if args.limit is not None and args.limit > 0:
        tracks = tracks[: args.limit]

    if not tracks:
        print(_c("33", "Tidak ada lagu yang ditemukan di file CSV."))
        return 0

    isrc_count = sum(1 for t in tracks if t.isrc)
    print(
        f"Memuat {_c('1', str(len(tracks)))} lagu dari {args.csv_file} "
        f"({isrc_count} memiliki ISRC)."
    )

    # 2. Resolve Qobuz credentials
    token = args.token or os.environ.get("QOBUZ_USER_AUTH_TOKEN", "").strip()
    app_id = args.app_id or os.environ.get("QOBUZ_APP_ID", "").strip()

    if not token:
        print(
            _c(
                "31",
                "Error: QOBUZ_USER_AUTH_TOKEN belum diisi.\n"
                "Salin .env.example menjadi .env lalu isi X-User-Auth-Token dari play.qobuz.com, "
                "atau kirim lewat --token.",
            ),
            file=sys.stderr,
        )
        return 1

    if not app_id:
        print("QOBUZ_APP_ID kosong — mencoba auto-detect dari play.qobuz.com...")
        try:
            app_id = fetch_web_app_id()
            print(f"Auto-detect berhasil: app_id = {_c('32', app_id)}")
        except QobuzAPIError as exc:
            print(_c("31", f"Error: {exc}"), file=sys.stderr)
            return 1

    client = QobuzClient(
        user_auth_token=token,
        app_id=app_id,
        request_delay=args.delay,
    )

    # 3. Verify credentials before matching
    print("Memverifikasi token Qobuz...")
    try:
        client.verify_auth()
    except QobuzAuthError as exc:
        print(_c("31", f"Autentikasi gagal: {exc}"), file=sys.stderr)
        return 1
    except QobuzAPIError as exc:
        print(_c("31", f"Gagal menghubungi Qobuz: {exc}"), file=sys.stderr)
        return 1
    print(_c("32", "Autentikasi Qobuz berhasil!\n"))

    # 4. Match tracks (with incremental checkpointing)
    cache = None if args.no_cache else MatchCache(args.cache)
    pairs: list[tuple[SpotifyTrack, MatchResult]] = []
    interrupted = False

    try:
        for i, track in enumerate(tracks, start=1):
            cached = cache.get(track.cache_key) if cache is not None else None
            if cached is not None:
                res = cached
                _print_progress(i, len(tracks), track, res, from_cache=True)
            else:
                try:
                    res = match_track(client, track, min_score=args.min_score)
                except QobuzAuthError as exc:
                    print(_c("31", f"\nToken Qobuz kedaluwarsa saat proses: {exc}"), file=sys.stderr)
                    interrupted = True
                    break
                except QobuzAPIError as exc:
                    res = MatchResult(status="not_found", score=0.0, reason=f"API error: {exc}")
                if cache is not None:
                    cache.set(track.cache_key, res)
                    if i % 10 == 0:
                        cache.save()
                _print_progress(i, len(tracks), track, res, from_cache=False)
            pairs.append((track, res))
    except KeyboardInterrupt:
        print(_c("33", "\nDihentikan oleh pengguna (Ctrl+C). Menyimpan progress ke cache..."))
        interrupted = True
    finally:
        if cache is not None:
            cache.save()

    # 5. Summary & CSV reports
    counts = Counter(r.status for _, r in pairs)
    hires_count = sum(
        1 for _, r in pairs if r.qobuz_track and (r.qobuz_track.hires or r.qobuz_track.maximum_bit_depth > 16)
    )

    print("\n" + "=" * 54)
    print(_c("1", "Ringkasan Matching"))
    print(f"  Exact ISRC     : {_c('32', str(counts['matched_isrc']))}")
    print(f"  Fuzzy High     : {_c('36', str(counts['matched_fuzzy']))}")
    print(f"  Needs Review   : {_c('33', str(counts['needs_review']))}")
    print(f"  Tidak Ditemukan: {_c('31', str(counts['not_found']))}")
    print(f"  Versi Hi-Res   : {hires_count}")
    print("=" * 54)

    full_report, unmatched_report = write_reports(pairs, args.report_dir)
    print(f"Laporan lengkap : {full_report}")
    print(f"Perlu dicek     : {unmatched_report}")

    if interrupted:
        print(_c("33", "Jalankan ulang perintah yang sama untuk melanjutkan dari checkpoint terakhir."))
        return 130

    if args.dry_run:
        print(_c("36", "\nMode --dry-run aktif: tidak ada perubahan yang dikirim ke akun Qobuz."))
        return 0

    # 6. Collect Qobuz track IDs to add (preserving order, deduplicated)
    allowed_statuses = {"matched_isrc", "matched_fuzzy"}
    if not args.skip_review:
        allowed_statuses.add("needs_review")

    ordered_ids: list[int] = []
    seen_qobuz_ids: set[int] = set()
    for _, res in pairs:
        if res.status in allowed_statuses and res.qobuz_track is not None:
            tid = res.qobuz_track.id
            if tid not in seen_qobuz_ids:
                seen_qobuz_ids.add(tid)
                ordered_ids.append(tid)

    if not ordered_ids:
        print(_c("33", "\nTidak ada lagu yang cocok untuk dimasukkan ke playlist Qobuz."))
        return 0

    # 7. Create or reuse Qobuz playlist & add tracks in batches
    try:
        playlist_id = args.playlist_id
        existing_ids: set[int] = set()
        if playlist_id is None:
            print(f'\nMembuat playlist Qobuz "{args.playlist_name}"...')
            created = client.create_playlist(
                name=args.playlist_name,
                description=args.playlist_description,
                is_public=args.public,
            )
            playlist_id = int(created["id"])
            print(f"Playlist dibuat! ID: {_c('32', str(playlist_id))}")
            if cache is not None:
                cache.set_meta("last_playlist_id", playlist_id)
                cache.save()
        else:
            print(f"\nMengambil daftar lagu yang sudah ada di playlist ID {playlist_id}...")
            existing_ids = set(client.get_playlist_track_ids(playlist_id))
            print(f"Sudah ada {len(existing_ids)} lagu di playlist target.")

        to_add = [tid for tid in ordered_ids if tid not in existing_ids]
        if to_add:
            print(f"Menambahkan {len(to_add)} lagu ke playlist Qobuz (batch 30)...")
            sent = client.add_tracks_to_playlist(playlist_id, to_add, batch_size=30, no_duplicate=True)
            print(_c("32", f"Selesai! {sent} lagu berhasil dikirim ke playlist ID {playlist_id}."))
        else:
            print(_c("32", "Semua lagu yang cocok sudah ada di playlist target."))

        print(f"Link playlist   : https://play.qobuz.com/playlist/{playlist_id}")

        if args.also_favorite:
            print(f"Menambahkan {len(ordered_ids)} lagu ke Qobuz Favorites...")
            client.add_favorites(ordered_ids, batch_size=30)
            print(_c("32", "Berhasil ditambahkan ke Qobuz Favorites."))
    except QobuzAPIError as exc:
        print(_c("31", f"Gagal menulis ke Qobuz: {exc}"), file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
