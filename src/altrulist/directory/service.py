"""Load the directory: fresh cache -> live refresh -> stale-cache fallback."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from altrulist.common import SafetyError

from .cache import SnapshotCache
from .models import Snapshot


@dataclass(frozen=True)
class LoadResult:
    snapshot: Snapshot
    source: str  # "cache" | "live" | "stale-cache"
    notes: tuple[str, ...] = field(default_factory=tuple)


class DirectoryUnavailable(RuntimeError):
    pass


def load_directory(
    cache: SnapshotCache,
    fetch: Callable[[], Snapshot] | None,
    *,
    force_refresh: bool = False,
    now: float | None = None,
) -> LoadResult:
    """``fetch`` is None for cache-only operation (no network). Failures never wipe a good cache."""
    cached = cache.load()
    if cached and not force_refresh and not cache.is_stale(cached, now):
        return LoadResult(cached, "cache")
    if fetch is None:
        if cached:
            return LoadResult(cached, "stale-cache", ("Cache-only mode; data may be out of date.",))
        raise DirectoryUnavailable("No cached directory data and live fetching is not enabled.")
    try:
        fresh = fetch()
        if not fresh.listings and cached and cached.listings:
            raise RuntimeError("API returned zero listings; refusing to replace existing cache")
    except (SafetyError, RuntimeError, OSError) as e:  # GeoDirError subclasses RuntimeError
        if cached:
            return LoadResult(cached, "stale-cache",
                              (f"Could not refresh directory ({e}); using cached data.",))
        raise DirectoryUnavailable(f"Directory unavailable and no cache exists: {e}") from e
    cache.save(fresh)
    return LoadResult(fresh, "live")
