"""Atomic JSON checkpoint cache for resumable migrations."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .models import MatchResult


class MatchCache:
    """Persists track match results so interrupted runs resume cleanly."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._matches: dict[str, dict[str, Any]] = {}
        self._meta: dict[str, Any] = {}
        self._dirty = False
        self.load()

    def load(self) -> None:
        if not self.path.is_file():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            self._matches = dict(data.get("matches") or {})
            self._meta = dict(data.get("meta") or {})

    def get(self, key: str) -> MatchResult | None:
        raw = self._matches.get(key)
        if not raw:
            return None
        try:
            return MatchResult.from_dict(raw)
        except (KeyError, TypeError, ValueError):
            return None

    def set(self, key: str, result: MatchResult) -> None:
        self._matches[key] = result.to_dict()
        self._dirty = True

    def get_meta(self, key: str, default: Any = None) -> Any:
        return self._meta.get(key, default)

    def set_meta(self, key: str, value: Any) -> None:
        self._meta[key] = value
        self._dirty = True

    def save(self) -> None:
        if not self._dirty:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.path.with_suffix(self.path.suffix + ".tmp")
        payload = {"meta": self._meta, "matches": self._matches}
        tmp_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp_path, self.path)
        self._dirty = False

    def __len__(self) -> int:
        return len(self._matches)
