"""Load the directory: fresh cache -> guarded live sync -> stale-cache fallback."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from .cache import SnapshotCache
from .models import Snapshot
from .sync import SyncLog, SyncReport, sync_directory


@dataclass(frozen=True)
class LoadResult:
    snapshot: Snapshot
    source: str  # "cache" | "live" | "stale-cache"
    notes: tuple[str, ...] = field(default_factory=tuple)
    report: SyncReport | None = None


class DirectoryUnavailable(RuntimeError):
    pass


def load_directory(
    cache: SnapshotCache,
    fetch: Callable[[], Snapshot] | None,
    *,
    force_refresh: bool = False,
    now: float | None = None,
    log: SyncLog | None = None,
    accept_large_removals: bool = False,
) -> LoadResult:
    """``fetch`` is None for cache-only operation (no network). Failures never wipe a good cache."""
    cached = cache.load()
    if cached and not force_refresh and not cache.is_stale(cached, now):
        return LoadResult(cached, "cache")
    if fetch is None:
        if cached:
            return LoadResult(cached, "stale-cache", ("Cache-only mode; data may be out of date.",))
        raise DirectoryUnavailable("No cached directory data and live fetching is not enabled.")
    snap, report = sync_directory(cache, fetch, log, accept_large_removals=accept_large_removals)
    if report.status == "ok" and snap is not None:
        return LoadResult(snap, "live", report=report)
    if cached:
        return LoadResult(cached, "stale-cache",
                          (f"Could not refresh directory ({report.error}); using cached data.",),
                          report)
    raise DirectoryUnavailable(f"Directory unavailable and no cache exists: {report.error}")
