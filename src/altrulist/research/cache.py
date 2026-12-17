"""Shared research cache: validated public research reused by Truly and (later) Letitia.

Stored separately from the authoritative WordPress snapshot and never written back to it.
Keyed by AltruList listing id; every fact keeps its source URL, retrieval date and content hash.
"""

from __future__ import annotations

import json
import os
import re
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .models import DEFAULT_TTL_DAYS, Conflict, Evidence, PublicContact, ResearchFact

SCHEMA = 3  # bump when extraction rules change: older cached facts are discarded and re-researched


@dataclass
class ResearchPolicy:
    """Freshness requirements per topic, in days. Configurable, never hard-wired."""
    ttl_days: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_TTL_DAYS))

    @classmethod
    def from_settings(cls, overrides: dict[str, float] | None) -> ResearchPolicy:
        p = cls()
        p.ttl_days.update(overrides or {})
        return p

    def ttl(self, topic: str) -> float:
        return self.ttl_days.get(topic, 30.0)


def _d(iso: str) -> date | None:
    try:
        return date.fromisoformat(iso[:10])
    except ValueError:
        return None


class ResearchCache:
    def __init__(self, path: str | os.PathLike[str] | None = None,
                 policy: ResearchPolicy | None = None) -> None:
        self.path = Path(path) if path else None
        self.policy = policy or ResearchPolicy()
        self._lock = threading.RLock()
        self.companies: dict[int, dict[str, object]] = {}
        self.hits = self.misses = 0
        self.invalidations = 0
        if self.path and self.path.exists():
            self._load()

    # ---- persistence ---------------------------------------------------------------------
    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))  # type: ignore[union-attr]
            if raw.get("schema") == SCHEMA:
                self.companies = {int(k): v for k, v in raw.get("companies", {}).items()}
        except (OSError, ValueError):
            self.companies = {}

    def save(self) -> None:
        if not self.path:
            return
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"schema": SCHEMA, "companies": self.companies}, indent=1),
                           encoding="utf-8")
            os.replace(tmp, self.path)

    # ---- access --------------------------------------------------------------------------
    def _co(self, cid: int, create: bool = False) -> dict[str, object] | None:
        c = self.companies.get(cid)
        if c is None and create:
            c = {"evidence": {}, "facts": [], "contacts": [], "fetched": {}, "hashes": {},
                 "conflicts": [], "identity": "unchecked", "name": ""}
            self.companies[cid] = c
        return c

    def facts(self, cid: int, *topics: str) -> list[ResearchFact]:
        c = self._co(cid)
        if not c:
            return []
        out = [ResearchFact.from_dict(f) for f in c["facts"]]  # type: ignore[union-attr]
        return [f for f in out if not topics or f.topic in topics]

    def evidence(self, cid: int) -> dict[str, Evidence]:
        c = self._co(cid)
        return {u: Evidence.from_dict(e) for u, e in c["evidence"].items()} if c else {}  # type: ignore[union-attr]

    def contacts(self, cid: int) -> list[PublicContact]:
        c = self._co(cid)
        return [PublicContact(**x) for x in c["contacts"]] if c else []  # type: ignore[union-attr, arg-type]

    def conflicts(self, cid: int) -> list[Conflict]:
        c = self._co(cid)
        if not c:
            return []
        return [Conflict(cid, x["topic"], [tuple(v) for v in x["values"]], x.get("note", ""))  # type: ignore[misc]
                for x in c["conflicts"]]  # type: ignore[union-attr]

    def identity(self, cid: int) -> str:
        c = self._co(cid)
        return str(c["identity"]) if c else "unchecked"

    # ---- freshness -----------------------------------------------------------------------
    def age_days(self, cid: int, topic: str, today: date) -> float | None:
        c = self._co(cid)
        if not c:
            return None
        got = _d(str(c["fetched"].get(topic, "")))  # type: ignore[union-attr]
        return None if got is None else float((today - got).days)

    def is_fresh(self, cid: int, topic: str, today: date) -> bool:
        age = self.age_days(cid, topic, today)
        return age is not None and age <= self.policy.ttl(topic)

    def stale_topics(self, cid: int, topics: set[str] | list[str], today: date) -> list[str]:
        return [t for t in topics if not self.is_fresh(cid, t, today)]

    def note_lookup(self, hit: bool) -> None:
        if hit:
            self.hits += 1
        else:
            self.misses += 1

    # ---- writes --------------------------------------------------------------------------
    def put_page(self, cid: int, name: str, evidence: Evidence, facts: list[ResearchFact],
                 contacts: list[PublicContact], topics: set[str] | list[str], identity: str) -> bool:
        """Store one retrieved page. Returns True if the page content changed since last time
        (in which case facts previously taken from that URL are replaced: automatic invalidation)."""
        with self._lock:
            c = self._co(cid, create=True)
            assert c is not None
            hashes: dict[str, str] = c["hashes"]  # type: ignore[assignment]
            changed = hashes.get(evidence.url) not in (None, evidence.content_hash)
            if changed:
                self.invalidations += 1
            # replace everything previously taken from this URL (dedupe + invalidation)
            c["facts"] = [f for f in c["facts"] if f["evidence_url"] != evidence.url]  # type: ignore[union-attr]
            c["contacts"] = [x for x in c["contacts"] if x["url"] != evidence.url]  # type: ignore[union-attr]
            c["facts"].extend(f.to_dict() for f in facts)  # type: ignore[union-attr]
            seen = {(x["kind"], x["value"]) for x in c["contacts"]}  # type: ignore[union-attr]
            for x in contacts:
                if (x.kind, x.value) not in seen:
                    c["contacts"].append(dict(x.__dict__))  # type: ignore[union-attr]
                    seen.add((x.kind, x.value))
            c["evidence"][evidence.url] = evidence.to_dict()  # type: ignore[index]
            hashes[evidence.url] = evidence.content_hash
            for t in topics:
                c["fetched"][t] = evidence.retrieved_on  # type: ignore[index]
            c["identity"], c["name"] = identity, name
            return changed

    def touch(self, cid: int, topics: set[str] | list[str], on: str) -> None:
        with self._lock:
            c = self._co(cid, create=True)
            for t in topics:
                c["fetched"][t] = on  # type: ignore[index]

    def set_conflicts(self, cid: int, conflicts: list[Conflict]) -> None:
        with self._lock:
            c = self._co(cid, create=True)
            c["conflicts"] = [{"topic": x.topic, "values": [list(v) for v in x.values],  # type: ignore[index]
                               "note": x.note} for x in conflicts]

    def invalidate(self, cid: int, topics: set[str] | list[str] | None = None) -> None:
        """Mark topics (or everything) as needing a refresh, e.g. when the listing's website
        changed. Facts stay readable until replaced, but are reported as outdated."""
        with self._lock:
            c = self._co(cid)
            if not c:
                return
            self.invalidations += 1
            if topics is None:
                c["fetched"], c["hashes"] = {}, {}
            else:
                for t in topics:
                    c["fetched"].pop(t, None)  # type: ignore[union-attr]

    def purge(self, cid: int) -> None:
        """Forget everything stored about a company (its website changed or it was removed)."""
        with self._lock:
            if self.companies.pop(cid, None) is not None:
                self.invalidations += 1

    # ---- reporting -----------------------------------------------------------------------
    def stats(self, today: date) -> dict[str, object]:
        n_facts = sum(len(c["facts"]) for c in self.companies.values())  # type: ignore[arg-type]
        stale = 0
        total = 0
        for cid, c in self.companies.items():
            for t in c["fetched"]:  # type: ignore[union-attr]
                total += 1
                stale += 0 if self.is_fresh(cid, t, today) else 1
        lookups = self.hits + self.misses
        sim = sum(1 for c in self.companies.values()
                  for e in c["evidence"].values() if e.get("simulated"))  # type: ignore[union-attr]
        return {"companies_researched": len(self.companies), "facts": n_facts,
                "topics_tracked": total, "topics_stale": stale,
                "cache_hit_rate": round(self.hits / lookups, 3) if lookups else None,
                "lookups": lookups, "invalidations": self.invalidations,
                "simulated_evidence": sim}


def _site(url: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", (url or "").strip().lower()).rstrip("/")


def invalidate_for_changes(cache: ResearchCache, old: Iterable[object], new: Iterable[object]) -> int:
    """Drop cached research that a listing change makes untrustworthy; returns companies touched.

    Website changed -> everything for that company (the pages we read may belong to someone else now).
    Categories / service area / city / region changed -> services and coverage topics.
    Listing removed -> all research for it. Description-only edits don't affect retrieved facts."""
    olds = {x.id: x for x in old}  # type: ignore[attr-defined]
    news = {x.id: x for x in new}  # type: ignore[attr-defined]
    touched = 0
    for lid in olds.keys() - news.keys():
        if cache.facts(lid) or cache.contacts(lid):
            cache.purge(lid)
            touched += 1
    for lid, n in news.items():
        o = olds.get(lid)
        if o is None:
            continue
        if _site(o.website) != _site(n.website):
            cache.purge(lid)  # facts from the previous website must not be shown for the new one
            touched += 1
        elif (tuple(o.categories), o.service_area, o.city, o.region) != (
                tuple(n.categories), n.service_area, n.city, n.region):
            cache.invalidate(lid, ["services", "coverage"])
            touched += 1
    if touched:
        cache.save()
    return touched
