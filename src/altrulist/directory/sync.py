"""Directory synchronization: diff, safety guard, log, and a scheduler-friendly entry point.

WordPress stays the system of record; this only maintains a read-only local snapshot.
The public API returns published listings only, so a vendor that was unpublished, expired, set
to draft, or deleted all look the same ("removed_or_unpublished"); they leave search at once.
Run the scheduled job with ``python -m altrulist.directory.sync`` (e.g. daily from the host's
scheduler). Nothing here schedules itself or deploys anything.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from altrulist.common import SafetyError

from .cache import SnapshotCache
from .models import Snapshot

DEFAULT_SYNC_LOG = Path("data/local/sync_log.jsonl")  # git-ignored
MAX_REMOVAL_FRACTION = 0.30
MIN_LISTINGS_FOR_GUARD = 5


@dataclass(frozen=True)
class SyncReport:
    status: str  # ok | fallback | suspicious | failed | skipped
    started_at: float
    finished_at: float
    added: tuple[int, ...] = ()
    updated: tuple[int, ...] = ()
    removed_or_unpublished: tuple[int, ...] = ()
    unchanged: int = 0
    total_after: int = 0
    used_cache: bool = False
    error: str = ""  # short, never contains response bodies or credentials
    notes: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @property
    def changed(self) -> bool:
        return bool(self.added or self.updated or self.removed_or_unpublished)


def diff_snapshots(old: Snapshot | None, new: Snapshot) -> tuple[list[int], list[int], list[int], int]:
    """Return (added, updated, removed, unchanged_count) by listing id."""
    old_map = {x.id: x for x in (old.listings if old else ())}
    new_map = {x.id: x for x in new.listings}
    added = sorted(set(new_map) - set(old_map))
    removed = sorted(set(old_map) - set(new_map))
    updated = sorted(i for i in set(new_map) & set(old_map) if new_map[i] != old_map[i])
    return added, updated, removed, len(set(new_map) & set(old_map)) - len(updated)


class SyncLog:
    """Append-only JSONL of SyncReports (ids and counts only; no vendor content)."""

    def __init__(self, path: str | Path = DEFAULT_SYNC_LOG) -> None:
        self.path = Path(path)

    def append(self, report: SyncReport) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(report.to_dict(), separators=(",", ":")) + "\n")

    def read(self, limit: int = 50) -> list[dict[str, object]]:
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()[-limit:]
        except OSError:
            return []
        out = []
        for ln in lines:
            try:
                out.append(json.loads(ln))
            except ValueError:
                continue
        return out

    def last(self) -> dict[str, object] | None:
        rows = self.read(1)
        return rows[-1] if rows else None


def sync_directory(
    cache: SnapshotCache,
    fetch: Callable[[], Snapshot],
    log: SyncLog | None = None,
    *,
    accept_large_removals: bool = False,
    clock: Callable[[], float] = time.time,
) -> tuple[Snapshot | None, SyncReport]:
    """Fetch, diff against the cache and save. Never replaces a good cache with a bad result.

    Returns (snapshot_to_use, report). ``snapshot_to_use`` is the fresh snapshot on success, the
    old cached one on fallback/suspicious/failed, or None if there is nothing at all.
    """
    start = clock()
    old = cache.load()

    def finish(report: SyncReport) -> tuple[Snapshot | None, SyncReport]:
        if log:
            log.append(report)
        return report_snapshot[0], report

    report_snapshot: list[Snapshot | None] = [old]
    try:
        fresh = fetch()
    except (SafetyError, RuntimeError, OSError) as e:  # GeoDirError is a RuntimeError
        status = "fallback" if old else "failed"
        return finish(SyncReport(status, start, clock(), used_cache=bool(old),
                                 total_after=len(old.listings) if old else 0,
                                 error=f"{type(e).__name__}: {str(e)[:200]}"))
    added, updated, removed, unchanged = diff_snapshots(old, fresh)
    if old and old.listings:
        if not fresh.listings:
            return finish(SyncReport("suspicious", start, clock(), used_cache=True,
                                     total_after=len(old.listings),
                                     error="API returned zero listings; kept existing snapshot"))
        frac = len(removed) / len(old.listings)
        if (len(old.listings) >= MIN_LISTINGS_FOR_GUARD and frac > MAX_REMOVAL_FRACTION
                and not accept_large_removals):
            return finish(SyncReport(
                "suspicious", start, clock(), removed_or_unpublished=tuple(removed),
                used_cache=True, total_after=len(old.listings),
                error=f"{len(removed)} of {len(old.listings)} listings would be removed; "
                      "kept existing snapshot (re-run with --accept-removals to confirm)"))
    cache.save(fresh)
    report_snapshot[0] = fresh
    return finish(SyncReport("ok", start, clock(), tuple(added), tuple(updated), tuple(removed),
                             unchanged, len(fresh.listings)))


def main(argv: list[str] | None = None) -> int:
    from altrulist.common import load_settings
    from altrulist.wordpress import GeoDirClient

    ap = argparse.ArgumentParser(prog="python -m altrulist.directory.sync",
                                 description="Refresh the local directory snapshot (read-only).")
    ap.add_argument("--cache", type=Path, default=None)
    ap.add_argument("--log", type=Path, default=DEFAULT_SYNC_LOG)
    ap.add_argument("--accept-removals", action="store_true",
                    help="accept a sync that removes more than 30%% of listings")
    args = ap.parse_args(argv)
    settings = load_settings()
    cache = SnapshotCache(args.cache) if args.cache else SnapshotCache()
    try:
        client = GeoDirClient(settings)
    except SafetyError as e:
        print(f"Blocked: {e}", file=sys.stderr)
        return 3
    _, report = sync_directory(cache, client.fetch_snapshot, SyncLog(args.log),
                               accept_large_removals=args.accept_removals)
    print(json.dumps({k: (len(v) if isinstance(v, tuple) else v)
                      for k, v in report.to_dict().items() if k != "notes"}))
    return 0 if report.status == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
