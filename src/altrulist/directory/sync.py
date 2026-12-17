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
from typing import Any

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
    mode: str = "full"  # full | incremental | webhook
    reviews_changed: int = 0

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


# ------------------------------------------------------------------ incremental + scheduling
def incremental_sync(client: Any, processor: Any, log: SyncLog | None = None, *,
                     clock: Callable[[], float] = time.time) -> SyncReport:
    """Cheap poll: list ids+modified stamps, fetch only what changed, route through the change
    processor. Unchanged content is never downloaded or re-analysed. ~2 requests when idle."""
    from .changes import ChangeEvent  # local import avoids a cycle at module load

    start = clock()
    held = {x.id: x for x in processor.snapshot.listings}
    held_reviews = {r.id: r for r in processor.snapshot.reviews}
    try:
        stubs = client.fetch_listing_stubs()
        reviews = client.fetch_reviews()
        events: list[ChangeEvent] = []
        live = {st.id for st in stubs}
        for st in stubs:
            if st.id not in held or held[st.id].modified != st.modified:
                x = client.fetch_listing(st.id, list(processor.snapshot.categories))
                if x is not None:
                    events.append(ChangeEvent(f"poll:listing:{st.id}:{st.modified}",
                                              "listing.upsert", st.id, st.modified, "poll",
                                              entity=x))
    except (SafetyError, RuntimeError, OSError) as e:
        rep = SyncReport("fallback", start, clock(), used_cache=True,
                         total_after=len(held), mode="incremental",
                         error=f"{type(e).__name__}: {str(e)[:200]}")
        if log:
            log.append(rep)
        return rep
    gone = sorted(set(held) - live)
    if (len(held) >= MIN_LISTINGS_FOR_GUARD and len(gone) / max(1, len(held)) > MAX_REMOVAL_FRACTION) \
            or (held and not stubs):
        rep = SyncReport("suspicious", start, clock(), removed_or_unpublished=tuple(gone),
                         used_cache=True, total_after=len(held), mode="incremental",
                         error=f"{len(gone)} of {len(held)} listings would disappear; "
                               "kept existing data (run a full sync to confirm)")
        if log:
            log.append(rep)
        return rep
    for lid in gone:
        events.append(ChangeEvent(f"poll:unpublish:{lid}:{held[lid].modified}",
                                  "listing.unpublish", lid, held[lid].modified, "poll"))
    new_review_ids = set()
    for r in reviews:
        new_review_ids.add(r.id)
        if r.id not in held_reviews or held_reviews[r.id] != r:
            events.append(ChangeEvent(f"poll:review:{r.id}:{r.modified or r.created}",
                                      "review.upsert", r.id, r.modified or r.created, "poll",
                                      entity=r))
    for rid, r in held_reviews.items():
        if rid not in new_review_ids and (reviews or not client_reviews_unreachable(client)):
            events.append(ChangeEvent(f"poll:review-del:{rid}:{r.modified or r.created}",
                                      "review.delete", rid, r.modified or r.created, "poll"))
    outs = processor.process_all(events)
    applied = [o for o in outs if o.changed]
    added = tuple(o.entity_id for o in applied if o.kind == "listing.upsert"
                  and o.entity_id not in held and o.entity_id is not None)
    updated = tuple(o.entity_id for o in applied if o.kind == "listing.upsert"
                    and o.entity_id in held and o.entity_id is not None)
    removed = tuple(o.entity_id for o in applied if o.kind == "listing.unpublish"
                    and o.entity_id is not None)
    failed = [o for o in outs if o.status == "failed"]
    rep = SyncReport("ok" if not failed else "fallback", start, clock(), added, updated, removed,
                     max(0, len(held) - len(updated) - len(removed)),
                     len(processor.snapshot.listings), used_cache=bool(failed), mode="incremental",
                     error=f"{len(failed)} event(s) failed" if failed else "",
                     reviews_changed=sum(1 for o in applied if o.kind.startswith("review.")))
    if log:
        log.append(rep)
    return rep


def client_reviews_unreachable(client: Any) -> bool:
    """fetch_reviews() returns [] both for 'no reviews' and 'endpoint not public'. Deleting every
    held review on an empty answer would be risky, so callers treat [] as 'unknown' unless
    the client says otherwise."""
    return not getattr(client, "reviews_endpoint_confirmed", False)


@dataclass(frozen=True)
class SchedulerConfig:
    incremental_every_s: float = 15 * 60
    full_hour_utc: int = 3  # nightly reconcile
    backoff_base_s: float = 60.0
    backoff_max_s: float = 15 * 60


class SyncScheduler:
    """Decides what is due; persists timestamps in the ChangeLedger. It never runs by itself:
    call ``tick()`` from a host scheduler (cron / task scheduler) or ``run_forever`` in a
    thread. Failures back off exponentially (bounded) instead of hammering the site."""

    def __init__(self, ledger: Any, run_incremental: Callable[[], SyncReport],
                 run_full: Callable[[], SyncReport], cfg: SchedulerConfig | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self.ledger, self.cfg, self._clock = ledger, cfg or SchedulerConfig(), clock
        self._jobs = {"incremental": run_incremental, "full": run_full}

    def _meta(self, k: str, default: float = 0.0) -> float:
        return float(self.ledger.meta.get(k, default) or default)

    def due(self, now: float | None = None) -> str | None:
        now = self._clock() if now is None else now
        if now < self._meta("next_retry_at"):
            return None
        day = time.strftime("%Y-%m-%d", time.gmtime(now))
        hour = time.gmtime(now).tm_hour
        last_full_day = time.strftime("%Y-%m-%d", time.gmtime(self._meta("last_full_ok")))
        if hour >= self.cfg.full_hour_utc and last_full_day != day:
            return "full"
        if now - self._meta("last_incremental_ok") >= self.cfg.incremental_every_s:
            return "incremental"
        return None

    def run(self, job: str) -> SyncReport:
        now = self._clock()
        rep = self._jobs[job]()
        ok = rep.status == "ok"
        if ok:
            self.ledger.meta[f"last_{job}_ok"] = now
            if job == "full":
                self.ledger.meta["last_incremental_ok"] = now
            self.ledger.meta["failures"] = 0
            self.ledger.meta["next_retry_at"] = 0
        else:
            n = int(self._meta("failures")) + 1
            self.ledger.meta["failures"] = n
            self.ledger.meta["next_retry_at"] = now + min(
                self.cfg.backoff_max_s, self.cfg.backoff_base_s * 2 ** (n - 1))
            self.ledger.meta["last_error"] = rep.error[:200]
        self.ledger.meta["last_run"] = {"job": job, "status": rep.status, "at": now}
        self.ledger.save()
        return rep

    def tick(self, now: float | None = None) -> SyncReport | None:
        job = self.due(now)
        return self.run(job) if job else None

    def run_forever(self, stop: Any, poll_s: float = 30.0) -> None:  # pragma: no cover - thread
        while not stop.is_set():
            try:
                self.tick()
            except Exception:  # noqa: BLE001, S110 - the loop must survive a bad cycle
                pass
            stop.wait(poll_s)


def main(argv: list[str] | None = None) -> int:
    from altrulist.common import load_settings
    from altrulist.wordpress import GeoDirClient

    ap = argparse.ArgumentParser(prog="python -m altrulist.directory.sync",
                                 description="Refresh the local directory snapshot (read-only).")
    ap.add_argument("--cache", type=Path, default=None)
    ap.add_argument("--log", type=Path, default=DEFAULT_SYNC_LOG)
    ap.add_argument("--mode", choices=("full", "incremental"), default="full",
                    help="full reconcile (nightly) or cheap incremental poll (every ~15 min)")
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
    if args.mode == "incremental":
        from .changes import AuditLog, ChangeLedger, ChangeProcessor
        snap = cache.load()
        if snap is None:
            print("No cache yet: run a full sync first.", file=sys.stderr)
            return 2
        processor = ChangeProcessor(cache, snap, ChangeLedger(), AuditLog(), client)
        report = incremental_sync(client, processor, SyncLog(args.log))
    else:
        _, report = sync_directory(cache, client.fetch_snapshot, SyncLog(args.log),
                                   accept_large_removals=args.accept_removals)
    print(json.dumps({k: (len(v) if isinstance(v, tuple) else v)
                      for k, v in report.to_dict().items() if k != "notes"}))
    return 0 if report.status == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
