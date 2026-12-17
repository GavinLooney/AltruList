"""Simulated website changes on an in-memory copy of the cached directory.

    python -m altrulist.truly.simulate

Demonstrates that new/changed/removed vendors and reviews change Truly's recommendations. Nothing
is written (no cache, no ledger), nothing touches WordPress, and no network or AI call is made.
The vendor and reviews below are FICTIONAL demo data.
"""

from __future__ import annotations

import copy
import sys
import time
from dataclasses import replace

from ..directory import DirectoryIndex, Review, SnapshotCache
from ..directory.changes import AuditLog, ChangeEvent, ChangeLedger, ChangeProcessor
from ..wordpress.geodir import listing_from_api
from .dialogue import Truly
from .events import EventLog

QUESTION = "We need a capital campaign consultant in Nevada."


class _NoDisk:
    """Cache stand-in: the simulation never writes to disk."""

    def save(self, snapshot: object) -> None:
        return None


def _show(title: str, snapshot: object) -> list[str]:
    t = Truly(DirectoryIndex(snapshot), events=EventLog(None))  # type: ignore[arg-type]
    r = t.handle(t.start_session(), QUESTION)
    print(f"\n=== {title}")
    names = []
    for i, rec in enumerate(r.recommendations, 1):
        l = rec.listing
        rating = f"{l.rating:.1f}/5 ({l.rating_count} reviews)" if l.rating_count else "no reviews"
        print(f"  {i}. {l.name} [{rec.fit_label}; {rating}]")
        names.append(l.name)
    if not names:
        print("  (no matching listings)")
    return names


def main(argv: list[str] | None = None) -> int:
    loaded = SnapshotCache().load()
    if loaded is None:
        print("No local cache found; run `python -m altrulist.directory.sync` first.")
        return 1
    snap = copy.deepcopy(loaded)
    proc = ChangeProcessor(_NoDisk(), snap, ChangeLedger(None), AuditLog(None),  # type: ignore[arg-type]
                           clock=time.time, sleep=lambda s: None)
    proc.ledger.seed_from(snap)
    n = [0]

    def send(kind: str, eid: int, modified: str, entity: object = None) -> None:
        n[0] += 1
        out = proc.process(ChangeEvent(f"sim:{n[0]}", kind, eid, modified, "simulation", None, entity))
        print(f"  event {kind} #{eid}: {out.status}")

    _show("Baseline (cached real data)", proc.snapshot)
    demo = listing_from_api({
        "id": 990001, "title": {"raw": "Sierra Summit Campaign Counsel (FICTIONAL DEMO)"},
        "link": "https://example.invalid/demo/", "status": "publish", "city": "Reno",
        "region": "Nevada", "country": "United States", "service_area": "Nevada",
        "post_category": [{"id": 1, "name": "Campaign Management", "slug": "campaign-management"}],
        "content": {"raw": "Capital campaign counsel for Nevada nonprofits."},
        "modified": "2999-01-01T00:00:00"})
    print("\nSimulated website change 1: a new vendor is approved")
    send("listing.upsert", demo.id, demo.modified, demo)
    _show("After new vendor", proc.snapshot)
    print("\nSimulated change 2: three reviews are published (one unverified)")
    for i, (stars, text, ok) in enumerate([(5, "They managed our capital campaign well.", True),
                                           (5, "Great capital campaign counsel.", True),
                                           (4, "Helpful with our campaign plan.", False)], 1):
        rv = Review(990100 + i, demo.id, stars, text, f"2999-01-0{i}T00:00:00",
                    f"2999-01-0{i}T00:00:00", ok)
        send("review.upsert", rv.id, rv.modified, rv)
    _show("After reviews", proc.snapshot)
    print("\nSimulated change 3: one review is deleted and the profile is edited")
    send("review.delete", 990101, "2999-02-01T00:00:00")
    edited = replace(proc.snapshot.listings[-1] if proc.snapshot.listings[-1].id == demo.id else demo,
                     modified="2999-02-02T00:00:00")
    send("listing.upsert", demo.id, edited.modified, edited)
    _show("After review removal", proc.snapshot)
    print("\nSimulated change 4: the vendor is unpublished")
    send("listing.unpublish", demo.id, "2999-03-01T00:00:00")
    _show("After unpublish", proc.snapshot)
    print("\nThe in-memory copy was discarded. No cache, WordPress or network was touched.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
