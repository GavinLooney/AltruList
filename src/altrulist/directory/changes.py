"""Change processing: one pipeline for webhook pushes, 15-minute polls and nightly reconciles.

WordPress stays the system of record. Every notification, whatever its source, becomes a
``ChangeEvent`` and goes through ``ChangeProcessor.process``, which provides:

  * duplicate prevention   (event ids; identical content hashes are "unchanged")
  * out-of-order safety    (an older version never overwrites a newer one; deletes leave a
                            tombstone so a late "update" cannot resurrect a removed listing)
  * safe removal           (unpublished / suspended / deleted all leave search immediately)
  * private-event hygiene  (registrations are only counted per day; no identity is accepted)
  * an audit trail         (hash-chained JSONL: ids, kinds, outcomes; never vendor content)

Nothing here touches WordPress except through an injected, read-only ``Fetcher``.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from .cache import SnapshotCache
from .models import Listing, Review, Snapshot

DEFAULT_AUDIT_LOG = Path("data/local/sync_audit.jsonl")  # git-ignored
DEFAULT_LEDGER = Path("data/local/change_ledger.json")  # git-ignored

KINDS = ("listing.upsert", "listing.unpublish", "listing.delete", "review.upsert",
         "review.delete", "registration.nonprofit", "registration.vendor", "page.changed")
LEDGER_MAX_EVENTS = 5000
APPLIED, DUPLICATE, STALE, UNCHANGED, REJECTED, FAILED = (
    "applied", "duplicate", "stale", "unchanged", "rejected", "failed")


@dataclass(frozen=True)
class ChangeEvent:
    event_id: str
    kind: str
    entity_id: int | None = None
    modified: str = ""  # ISO timestamp of the entity version this event describes
    source: str = "webhook"  # webhook | poll | reconcile
    payload: dict[str, Any] | None = None  # public entity fields only (never account data)
    entity: Any = field(default=None, compare=False)  # already-parsed Listing/Review (polls)


@dataclass(frozen=True)
class Outcome:
    status: str
    event_id: str
    kind: str
    entity_id: int | None = None
    detail: str = ""

    @property
    def changed(self) -> bool:
        return self.status == APPLIED


class Fetcher(Protocol):
    """Read-only access to the authoritative directory (GeoDirClient implements this)."""

    def fetch_listing(self, listing_id: int, categories: list[Any]) -> Listing | None: ...
    def fetch_review(self, review_id: int) -> Review | None: ...


def parse_ts(value: str) -> float | None:
    """ISO-8601 (with or without timezone / 'T') to epoch seconds, else None."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00").replace(" ", "T"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.timestamp()


def content_hash(obj: dict[str, object]) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:20]


def parse_webhook(data: dict[str, Any]) -> ChangeEvent:
    """Strictly validate a notification body. Unknown keys are dropped; registration events
    carry no entity or data at all (privacy)."""
    kind = str(data["kind"])
    if kind not in KINDS:
        raise ValueError("unknown kind")
    event_id = str(data["event_id"])[:200]
    if kind.startswith("registration."):
        return ChangeEvent(event_id, kind, None, "", "webhook", None)
    eid = data.get("entity_id")
    if eid is not None and (isinstance(eid, bool) or not isinstance(eid, int)):
        raise ValueError("entity_id must be an integer")
    payload = data.get("data")
    if payload is not None and not isinstance(payload, dict):
        raise ValueError("data must be an object")
    return ChangeEvent(event_id, kind, eid, str(data.get("modified", ""))[:40], "webhook", payload)


# ---------------------------------------------------------------------------------- audit
class AuditLog:
    """Append-only, hash-chained JSONL. Tampering or truncation in the middle is detectable."""

    def __init__(self, path: str | os.PathLike[str] | None = DEFAULT_AUDIT_LOG,
                 clock: Callable[[], float] = time.time) -> None:
        self.path = Path(path) if path else None
        self._clock = clock
        self.rows: list[dict[str, object]] = []
        if self.path and self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                try:
                    self.rows.append(json.loads(line))
                except ValueError:
                    continue

    @staticmethod
    def _digest(row: dict[str, object]) -> str:
        body = {k: v for k, v in row.items() if k != "hash"}
        return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()

    def record(self, event_id: str, kind: str, entity_id: int | None, outcome: str,
               detail: str = "", source: str = "") -> dict[str, object]:
        row: dict[str, object] = {
            "seq": len(self.rows) + 1, "ts": round(self._clock(), 3), "event_id": event_id[:120],
            "kind": kind[:40], "entity_id": entity_id, "outcome": outcome, "source": source[:20],
            "detail": detail[:200], "prev": self.rows[-1]["hash"] if self.rows else "",
        }
        row["hash"] = self._digest(row)
        self.rows.append(row)
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row) + "\n")
        return row

    def verify(self) -> bool:
        prev = ""
        for i, row in enumerate(self.rows, 1):
            if row.get("seq") != i or row.get("prev") != prev or row.get("hash") != self._digest(row):
                return False
            prev = str(row["hash"])
        return True

    def tail(self, n: int = 50) -> list[dict[str, object]]:
        return self.rows[-n:]

    def counts(self, since: float = 0.0) -> dict[str, int]:
        out: dict[str, int] = {}
        for r in self.rows:
            if float(r["ts"]) >= since:  # type: ignore[arg-type]
                out[str(r["outcome"])] = out.get(str(r["outcome"]), 0) + 1
        return out


# ---------------------------------------------------------------------------------- ledger
class ChangeLedger:
    """Remembers processed event ids, the newest version applied per entity, tombstones for
    removed entities, daily private registration counts, and scheduler timestamps."""

    def __init__(self, path: str | os.PathLike[str] | None = DEFAULT_LEDGER) -> None:
        self.path = Path(path) if path else None
        self.events: list[str] = []
        self._event_set: set[str] = set()
        self.entities: dict[str, dict[str, object]] = {}  # "listing:12" -> {modified, hash, deleted}
        self.registrations: dict[str, dict[str, int]] = {}  # day -> {"nonprofit": n, "vendor": n}
        self.meta: dict[str, object] = {}
        if self.path and self.path.exists():
            try:
                d = json.loads(self.path.read_text(encoding="utf-8"))
                self.events = [str(x) for x in d.get("events", [])]
                self._event_set = set(self.events)
                self.entities = d.get("entities", {})
                self.registrations = d.get("registrations", {})
                self.meta = d.get("meta", {})
            except (OSError, ValueError):
                pass

    def seen(self, event_id: str) -> bool:
        return event_id in self._event_set

    def remember(self, event_id: str) -> None:
        if event_id in self._event_set:
            return
        self.events.append(event_id)
        self._event_set.add(event_id)
        if len(self.events) > LEDGER_MAX_EVENTS:
            for old in self.events[:len(self.events) - LEDGER_MAX_EVENTS]:
                self._event_set.discard(old)
            self.events = self.events[-LEDGER_MAX_EVENTS:]

    def save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"events": self.events, "entities": self.entities,
                       "registrations": self.registrations, "meta": self.meta}, fh)
        os.replace(tmp, self.path)

    def seed_from(self, snap: Snapshot) -> None:
        """After a full reconcile: entity versions mirror the snapshot; tombstones for ids now
        present are cleared (an old delete must not block a legitimately re-published listing)."""
        for x in snap.listings:
            self.entities[f"listing:{x.id}"] = {"modified": x.modified, "hash": content_hash(x.to_dict())}
        for r in snap.reviews:
            self.entities[f"review:{r.id}"] = {"modified": r.modified or r.created,
                                              "hash": content_hash(r.to_dict())}


# ------------------------------------------------------------------------------ processor
@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    base_delay_s: float = 2.0
    max_delay_s: float = 30.0

    def delay(self, attempt: int) -> float:
        return min(self.max_delay_s, self.base_delay_s * (2 ** attempt))


class ChangeProcessor:
    def __init__(self, cache: SnapshotCache | None, snapshot: Snapshot, ledger: ChangeLedger,
                 audit: AuditLog, fetcher: Fetcher | None = None, *,
                 retry: RetryPolicy | None = None, clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.cache, self.snapshot = cache, snapshot
        # optional callback(old_listings, new_listings), e.g. to drop cached research for changed sites
        self.on_listing_change: Callable[[list, list], None] | None = None
        self.ledger, self.audit, self.fetcher = ledger, audit, fetcher
        self.retry, self._clock, self._sleep = retry or RetryPolicy(), clock, sleep
        self.stats: dict[str, int] = {"reviews_processed": 0, "rating_changes": 0}
        self.rating_changes: list[dict[str, object]] = []  # {listing_id, old, new, day}

    # ---- helpers
    def _log(self, ev: ChangeEvent, status: str, detail: str = "") -> Outcome:
        self.audit.record(ev.event_id, ev.kind, ev.entity_id, status, detail, ev.source)
        return Outcome(status, ev.event_id, ev.kind, ev.entity_id, detail)

    def _with_retry(self, fn: Callable[[], Any]) -> Any:
        last: Exception | None = None
        for attempt in range(self.retry.max_attempts):
            try:
                return fn()
            except (RuntimeError, OSError) as e:  # network/API errors only
                last = e
                if attempt + 1 < self.retry.max_attempts:
                    self._sleep(self.retry.delay(attempt))
        raise RuntimeError(f"{type(last).__name__}: {str(last)[:120]}") from last

    def _avg(self, listing_id: int, reviews: tuple[Review, ...]) -> tuple[float, int]:
        rs = [r.rating for r in reviews if r.listing_id == listing_id]
        return (round(sum(rs) / len(rs), 2), len(rs)) if rs else (0.0, 0)

    # ---- public
    def process(self, ev: ChangeEvent) -> Outcome:
        if ev.kind not in KINDS or not ev.event_id or len(ev.event_id) > 200:
            return self._log(ev, REJECTED, "unknown or malformed event")
        if self.ledger.seen(ev.event_id):
            return self._log(ev, DUPLICATE)
        try:
            out = self._apply(ev)
        except Exception as e:  # noqa: BLE001 - one bad event must not stop the pipeline
            return self._log(ev, FAILED, f"{type(e).__name__}: {str(e)[:120]}")
        if out.status != FAILED:
            self.ledger.remember(ev.event_id)
        return out

    def process_all(self, events: list[ChangeEvent]) -> list[Outcome]:
        outs = [self.process(e) for e in events]
        if any(o.changed for o in outs):
            self.commit()
        self.ledger.save()
        return outs

    def commit(self) -> None:
        if self.cache is not None:
            self.cache.save(self.snapshot)

    # ---- apply
    def _apply(self, ev: ChangeEvent) -> Outcome:
        if ev.kind.startswith("registration."):  # private: counts only, never identities
            day = time.strftime("%Y-%m-%d", time.gmtime(self._clock()))
            who = ev.kind.split(".")[1]
            self.ledger.registrations.setdefault(day, {}).setdefault(who, 0)
            self.ledger.registrations[day][who] += 1
            return self._log(ev, APPLIED, "counted")
        if ev.kind == "page.changed":
            return self._log(ev, APPLIED, "page change noted for human review")
        if ev.entity_id is None:
            return self._log(ev, REJECTED, "missing entity id")
        if ev.kind.startswith("listing."):
            return self._apply_listing(ev)
        return self._apply_review(ev)

    def _version_check(self, key: str, modified: str, new_hash: str | None) -> str | None:
        st = self.ledger.entities.get(key)
        if not st:
            return None
        old_ts, new_ts = parse_ts(str(st.get("modified", ""))), parse_ts(modified)
        if old_ts is not None and new_ts is not None and new_ts < old_ts:
            return STALE
        if st.get("deleted"):
            if new_ts is None or old_ts is None or new_ts <= old_ts:
                return STALE  # cannot prove it is newer than the removal
            return None
        if new_hash is not None and st.get("hash") == new_hash:
            return UNCHANGED
        return None

    def _apply_listing(self, ev: ChangeEvent) -> Outcome:
        lid = ev.entity_id
        assert lid is not None
        key = f"listing:{lid}"
        listings = {x.id: x for x in self.snapshot.listings}
        if ev.kind in {"listing.unpublish", "listing.delete"}:
            if self._version_check(key, ev.modified, None) == STALE and not (
                    self.ledger.entities.get(key, {}).get("deleted")):
                return self._log(ev, STALE, "older than the version we hold")
            if lid not in listings:
                self.ledger.entities[key] = {"modified": ev.modified, "deleted": True}
                return self._log(ev, UNCHANGED, "already absent")
            gone = listings.pop(lid)
            if self.on_listing_change is not None:
                self.on_listing_change([gone], [])
            reviews = tuple(r for r in self.snapshot.reviews if r.listing_id != lid)
            self.snapshot = replace(self.snapshot, listings=tuple(listings.values()),
                                    reviews=reviews, fetched_at=self._clock())
            self.ledger.entities[key] = {"modified": ev.modified, "deleted": True}
            return self._log(ev, APPLIED, "removed from search")
        # upsert
        listing = self._load_listing(ev)
        if listing is None:
            return self._log(ev, REJECTED, "no usable listing data")
        avg, n = self._avg(lid, self.snapshot.reviews)
        if n:  # our review set is authoritative for the aggregate once reviews exist
            listing = replace(listing, rating=avg, rating_count=n)
        h = content_hash(listing.to_dict())
        verdict = self._version_check(key, listing.modified or ev.modified, h)
        if verdict:
            return self._log(ev, verdict)
        previous = listings.get(lid)
        listings[lid] = listing
        if self.on_listing_change is not None:
            self.on_listing_change([previous] if previous else [], [listing])
        self.snapshot = replace(self.snapshot, listings=tuple(sorted(listings.values(),
                                                                     key=lambda x: x.id)),
                                fetched_at=self._clock())
        self.ledger.entities[key] = {"modified": listing.modified or ev.modified, "hash": h}
        return self._log(ev, APPLIED, "listing added/updated")

    def _load_listing(self, ev: ChangeEvent) -> Listing | None:
        if isinstance(ev.entity, Listing):
            return ev.entity
        if ev.payload is not None:
            from altrulist.wordpress.geodir import category_info_key, listing_from_api
            keys = {category_info_key(c.name): c.name for c in self.snapshot.categories}
            return listing_from_api(ev.payload, keys)
        if self.fetcher is None:
            return None
        return self._with_retry(lambda: self.fetcher.fetch_listing(  # type: ignore[union-attr]
            int(ev.entity_id or 0), list(self.snapshot.categories)))

    def _apply_review(self, ev: ChangeEvent) -> Outcome:
        rid = ev.entity_id
        assert rid is not None
        key = f"review:{rid}"
        reviews = {r.id: r for r in self.snapshot.reviews}
        if ev.kind == "review.delete":
            if rid not in reviews:
                self.ledger.entities[key] = {"modified": ev.modified, "deleted": True}
                return self._log(ev, UNCHANGED, "already absent")
            gone = reviews.pop(rid)
            self._set_reviews(tuple(reviews.values()), gone.listing_id)
            self.ledger.entities[key] = {"modified": ev.modified, "deleted": True}
            self.stats["reviews_processed"] += 1
            return self._log(ev, APPLIED, "review removed; rating recomputed")
        review = self._load_review(ev)
        if review is None:
            return self._log(ev, REJECTED, "no usable review data (or not approved)")
        h = content_hash(review.to_dict())
        verdict = self._version_check(key, review.modified or review.created or ev.modified, h)
        if verdict:
            return self._log(ev, verdict)
        reviews[rid] = review
        self._set_reviews(tuple(reviews.values()), review.listing_id)
        self.ledger.entities[key] = {"modified": review.modified or review.created, "hash": h}
        self.stats["reviews_processed"] += 1
        return self._log(ev, APPLIED, "review added/edited; rating recomputed")

    def _load_review(self, ev: ChangeEvent) -> Review | None:
        if isinstance(ev.entity, Review):
            return ev.entity
        if ev.payload is not None:
            from altrulist.wordpress.geodir import review_from_api
            return review_from_api(ev.payload)
        if self.fetcher is None:
            return None
        return self._with_retry(lambda: self.fetcher.fetch_review(int(ev.entity_id or 0)))  # type: ignore[union-attr]

    def _set_reviews(self, reviews: tuple[Review, ...], listing_id: int) -> None:
        """Replace the review set and refresh that listing's rating aggregate from it."""
        listings = list(self.snapshot.listings)
        for i, x in enumerate(listings):
            if x.id == listing_id:
                avg, n = self._avg(listing_id, reviews)
                if (avg, n) != (x.rating, x.rating_count):
                    self.stats["rating_changes"] += 1
                    self.rating_changes.append({"listing_id": listing_id, "old": x.rating,
                                                "new": avg, "count": n,
                                                "day": time.strftime("%Y-%m-%d",
                                                                     time.gmtime(self._clock()))})
                    listings[i] = replace(x, rating=avg, rating_count=n)
        self.snapshot = replace(self.snapshot, listings=tuple(listings),
                                reviews=tuple(sorted(reviews, key=lambda r: r.id)),
                                fetched_at=self._clock())
