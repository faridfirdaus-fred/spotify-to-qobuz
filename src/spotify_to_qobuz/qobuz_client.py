"""Pure-stdlib Qobuz REST API client (v0.2)."""

from __future__ import annotations

import gzip
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .models import QobuzTrack

BASE_URL = "https://www.qobuz.com/api.json/0.2"
WEB_PLAYER_LOGIN_URL = "https://play.qobuz.com/login"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class QobuzAPIError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None, payload: Any = None):
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload


class QobuzAuthError(QobuzAPIError):
    """Raised when X-App-Id or X-User-Auth-Token is invalid or expired."""


def fetch_web_app_id(timeout: float = 15.0) -> str:
    """Attempt to extract the active Qobuz web player app_id from play.qobuz.com."""
    req = urllib.request.Request(
        WEB_PLAYER_LOGIN_URL,
        headers={"User-Agent": DEFAULT_USER_AGENT},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
    except Exception as exc:
        raise QobuzAPIError(
            f"Gagal mengambil halaman play.qobuz.com untuk auto-detect app_id: {exc}. "
            "Silakan isi QOBUZ_APP_ID secara manual dari DevTools."
        ) from exc

    bundle_match = re.search(r'<script\s+src="(/resources/[^"]+/bundle\.js)"', html)
    if not bundle_match:
        raise QobuzAPIError(
            "Tidak menemukan bundle.js di play.qobuz.com. "
            "Silakan isi QOBUZ_APP_ID secara manual dari DevTools."
        )

    bundle_url = urllib.parse.urljoin("https://play.qobuz.com", bundle_match.group(1))
    bundle_req = urllib.request.Request(bundle_url, headers={"User-Agent": DEFAULT_USER_AGENT})
    try:
        with urllib.request.urlopen(bundle_req, timeout=timeout) as resp:
            raw = resp.read()
            if resp.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
            js_text = raw.decode("utf-8", errors="ignore")
    except Exception as exc:
        raise QobuzAPIError(
            f"Gagal mengunduh bundle.js Qobuz: {exc}. "
            "Silakan isi QOBUZ_APP_ID secara manual dari DevTools."
        ) from exc

    app_id_match = re.search(
        r'production:\{api:\{appId:"(?P<app_id>\d+)"', js_text
    ) or re.search(r'app_id:"(?P<app_id>\d{9})"', js_text)
    if not app_id_match:
        raise QobuzAPIError(
            "Tidak dapat mengekstrak app_id dari bundle.js Qobuz. "
            "Silakan isi QOBUZ_APP_ID secara manual dari DevTools."
        )
    return app_id_match.group("app_id")


class QobuzClient:
    """Thin, rate-limited, retry-aware Qobuz API v0.2 client."""

    def __init__(
        self,
        user_auth_token: str,
        app_id: str,
        *,
        request_delay: float = 0.25,
        timeout: float = 20.0,
        max_retries: int = 4,
    ) -> None:
        if not user_auth_token:
            raise ValueError("user_auth_token tidak boleh kosong.")
        if not app_id:
            raise ValueError("app_id tidak boleh kosong.")

        self.user_auth_token = user_auth_token.strip()
        self.app_id = app_id.strip()
        self.request_delay = max(0.0, request_delay)
        self.timeout = timeout
        self.max_retries = max(1, max_retries)
        self._last_request_ts = 0.0

    def _throttle(self) -> None:
        if self.request_delay <= 0:
            return
        elapsed = time.monotonic() - self._last_request_ts
        if elapsed < self.request_delay:
            time.sleep(self.request_delay - elapsed)

    def _request(
        self,
        method: str,
        endpoint: str,
        *,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = f"{BASE_URL}/{endpoint.lstrip('/')}"
        if params:
            filtered = {k: v for k, v in params.items() if v is not None}
            url = f"{url}?{urllib.parse.urlencode(filtered)}"

        body_bytes: bytes | None = None
        headers = {
            "X-App-Id": self.app_id,
            "X-User-Auth-Token": self.user_auth_token,
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
        }

        if data is not None:
            filtered_data = {k: v for k, v in data.items() if v is not None}
            body_bytes = urllib.parse.urlencode(filtered_data).encode("utf-8")
            headers["Content-Type"] = "application/x-www-form-urlencoded; charset=utf-8"

        last_err: Exception | None = None
        for attempt in range(self.max_retries):
            self._throttle()
            self._last_request_ts = time.monotonic()
            req = urllib.request.Request(url, data=body_bytes, headers=headers, method=method.upper())
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    raw = resp.read()
                    if resp.headers.get("Content-Encoding") == "gzip":
                        raw = gzip.decompress(raw)
                    return json.loads(raw.decode("utf-8"))
            except urllib.error.HTTPError as exc:
                status = exc.code
                raw_body = exc.read()
                if exc.headers and exc.headers.get("Content-Encoding") == "gzip":
                    try:
                        raw_body = gzip.decompress(raw_body)
                    except Exception:
                        pass
                text = raw_body.decode("utf-8", errors="ignore")
                try:
                    payload = json.loads(text)
                except ValueError:
                    payload = text

                if status in (400, 401, 403):
                    msg = payload.get("message", text) if isinstance(payload, dict) else text
                    if status in (401, 403) or "app_id" in str(msg).lower() or "token" in str(msg).lower():
                        raise QobuzAuthError(
                            f"Autentikasi Qobuz gagal (HTTP {status}): {msg}. "
                            "Pastikan X-User-Auth-Token dan X-App-Id masih aktif.",
                            status_code=status,
                            payload=payload,
                        ) from exc
                    raise QobuzAPIError(
                        f"Qobuz API error (HTTP {status}) pada {endpoint}: {msg}",
                        status_code=status,
                        payload=payload,
                    ) from exc

                if status == 429 or status >= 500:
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    backoff = (
                        float(retry_after)
                        if retry_after and retry_after.isdigit()
                        else min(30.0, (2**attempt) * 1.5)
                    )
                    last_err = QobuzAPIError(
                        f"Qobuz temporary error HTTP {status} pada {endpoint}: {payload}",
                        status_code=status,
                        payload=payload,
                    )
                    if attempt + 1 < self.max_retries:
                        time.sleep(backoff)
                        continue
                    raise last_err from exc

                raise QobuzAPIError(
                    f"Qobuz API error HTTP {status} pada {endpoint}: {payload}",
                    status_code=status,
                    payload=payload,
                ) from exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_err = QobuzAPIError(f"Koneksi ke Qobuz gagal pada {endpoint}: {exc}")
                if attempt + 1 < self.max_retries:
                    time.sleep(min(15.0, (2**attempt) * 1.5))
                    continue
                raise last_err from exc

        raise last_err or QobuzAPIError(f"Request gagal pada {endpoint}")

    def verify_auth(self) -> dict[str, Any]:
        """Verify token & app_id by listing 1 user playlist."""
        return self._request("GET", "playlist/getUserPlaylists", params={"limit": 1, "offset": 0})

    def search_tracks(self, query: str, *, limit: int = 15) -> list[QobuzTrack]:
        """Search Qobuz catalog for tracks matching query."""
        query = query.strip()
        if not query:
            return []
        resp = self._request("GET", "track/search", params={"query": query, "limit": limit})
        items = (resp.get("tracks") or {}).get("items") or []
        return [QobuzTrack.from_api(item) for item in items if item.get("id") is not None]

    def create_playlist(
        self,
        name: str,
        *,
        description: str = "",
        is_public: bool = False,
        is_collaborative: bool = False,
    ) -> dict[str, Any]:
        """Create a new Qobuz playlist and return its API response dict (including 'id')."""
        return self._request(
            "POST",
            "playlist/create",
            data={
                "name": name,
                "description": description,
                "is_public": "1" if is_public else "0",
                "is_collaborative": "1" if is_collaborative else "0",
            },
        )

    def get_playlist_track_ids(self, playlist_id: int) -> list[int]:
        """Fetch all existing track IDs in a Qobuz playlist (paginated)."""
        track_ids: list[int] = []
        offset = 0
        limit = 500
        while True:
            resp = self._request(
                "GET",
                "playlist/get",
                params={
                    "playlist_id": playlist_id,
                    "extra": "tracks",
                    "limit": limit,
                    "offset": offset,
                },
            )
            tracks_obj = resp.get("tracks") or {}
            items = tracks_obj.get("items") or []
            if not items:
                break
            for item in items:
                if item.get("id") is not None:
                    track_ids.append(int(item["id"]))
            total = int(tracks_obj.get("total") or len(track_ids))
            offset += len(items)
            if offset >= total or len(items) < limit:
                break
        return track_ids

    def add_tracks_to_playlist(
        self,
        playlist_id: int,
        track_ids: list[int],
        *,
        batch_size: int = 30,
        no_duplicate: bool = True,
    ) -> int:
        """Add track IDs to a playlist in batches, preserving order. Returns count sent."""
        if not track_ids:
            return 0
        sent = 0
        for start in range(0, len(track_ids), batch_size):
            chunk = track_ids[start : start + batch_size]
            self._request(
                "POST",
                "playlist/addTracks",
                data={
                    "playlist_id": str(playlist_id),
                    "track_ids": ",".join(str(tid) for tid in chunk),
                    "no_duplicate": "1" if no_duplicate else "0",
                },
            )
            sent += len(chunk)
        return sent

    def add_favorites(self, track_ids: list[int], *, batch_size: int = 30) -> int:
        """Optionally favorite tracks on Qobuz in batches."""
        if not track_ids:
            return 0
        sent = 0
        for start in range(0, len(track_ids), batch_size):
            chunk = track_ids[start : start + batch_size]
            self._request(
                "POST",
                "favorite/create",
                data={"track_ids": ",".join(str(tid) for tid in chunk)},
            )
            sent += len(chunk)
        return sent
