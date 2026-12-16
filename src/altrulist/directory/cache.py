"""Local JSON snapshot cache (atomic writes, TTL)."""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path

from .models import Snapshot

DEFAULT_CACHE_PATH = Path("data/local/directory_snapshot.json")  # git-ignored
DEFAULT_TTL_SECONDS = 24 * 3600


class SnapshotCache:
    def __init__(self, path: str | os.PathLike[str] = DEFAULT_CACHE_PATH,
                 ttl_seconds: float = DEFAULT_TTL_SECONDS) -> None:
        self.path = Path(path)
        self.ttl_seconds = ttl_seconds

    def load(self) -> Snapshot | None:
        """Return the cached snapshot, or None if missing/corrupt (never raises)."""
        try:
            return Snapshot.from_dict(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def save(self, snapshot: Snapshot) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(snapshot.to_dict(), fh, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def is_stale(self, snapshot: Snapshot, now: float | None = None) -> bool:
        return ((time.time() if now is None else now) - snapshot.fetched_at) > self.ttl_seconds
