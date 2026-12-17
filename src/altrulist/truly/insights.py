"""Shared intelligence for Truly -> Letitia and the dashboard: aggregates only, no user content.

Truly contributes anonymous demand signals; this module combines them with what the directory
already holds to say where coverage and data quality are weak. Letitia (not yet built) will read
these to decide which providers to recruit and which profiles to research. Nothing here contacts
anyone, and every proposed profile change must pass human approval (see letitia.ProposedUpdate).
"""

from __future__ import annotations

from collections import Counter
from datetime import date

from altrulist.directory.models import Snapshot
from altrulist.directory.search import _STATES

from .knowledge import KnowledgeBase
from .profile import STALE_MONTHS, build_profile

FIELDS = ("specialties", "nonprofit_experience", "geography", "pricing", "credentials", "years")


def vendor_data_quality(snapshot: Snapshot, kb: KnowledgeBase, today: date | None = None,
                        stale_months: int = STALE_MONTHS) -> dict[str, object]:
    """Real counts from the loaded directory: completeness, outdated profiles, verification."""
    today = today or date.today()
    n = len(snapshot.listings)
    have = Counter()
    outdated: list[dict[str, object]] = []
    for x in snapshot.listings:
        comp = kb.completeness(x.id)
        have.update(k for k, v in comp.items() if v)
        p = build_profile(x, today)
        if p.months_since_update is not None and p.months_since_update >= stale_months:
            outdated.append({"id": x.id, "name": x.name, "months": p.months_since_update})
    outdated.sort(key=lambda r: -int(r["months"]))  # type: ignore[call-overload]
    return {
        "listings": n,
        "completeness": {f: {"have": have[f], "missing": n - have[f],
                             "pct": round(100 * have[f] / n) if n else 0} for f in FIELDS},
        "outdated_profiles": {"count": len(outdated), "threshold_months": stale_months,
                              "oldest": outdated[:10]},
        "verification": {"not_available": n, "verified": 0},
        "with_reviews": sum(1 for x in snapshot.listings if x.rating_count),
    }


def coverage(snapshot: Snapshot) -> dict[str, object]:
    cats: Counter[str] = Counter()
    states: Counter[str] = Counter()
    national = 0
    for x in snapshot.listings:
        cats.update(x.categories)
        st = x.region.strip()
        name = _STATES.get(st.upper(), st.lower()) if st else ""
        if name:
            states[name] += 1
        if any(w in x.service_area.lower() for w in ("national", "nationwide", "united states")):
            national += 1
    return {"category_counts": {c.name: cats.get(c.name, 0) for c in snapshot.categories},
            "providers_by_state": dict(states), "national_providers": national}


def shared_intelligence(events, snapshot: Snapshot, kb: KnowledgeBase,
                        today: date | None = None) -> dict[str, object]:
    """Everything Letitia is allowed to learn from Truly. Anonymous aggregates only."""
    cov = coverage(snapshot)
    counts = cov["category_counts"]  # type: ignore[assignment]
    demand = events.demand_priorities()
    requested = Counter()
    for e in events.events:
        if e["type"] in {"demand", "requirement"}:
            requested[str(e["category"])] += 1
    underserved = [{"category": c, "requests": n, "providers": counts.get(c, 0)}  # type: ignore[attr-defined]
                   for c, n in requested.most_common() if counts.get(c, 0) <= 1  # type: ignore[attr-defined]
                   and c != "unclassified"]
    gaps: Counter[str] = Counter()
    provs = cov["providers_by_state"]  # type: ignore[assignment]
    for d in demand:
        region = str(d["region"]).lower()
        if region != "unspecified" and provs.get(region, 0) == 0:  # type: ignore[attr-defined]
            gaps[region] += int(d["count"])  # type: ignore[call-overload]
    quality = vendor_data_quality(snapshot, kb, today)
    return {
        "frequently_requested": requested.most_common(10),
        "unmet_demand": demand[:15],
        "empty_categories": sorted(c for c, n in counts.items() if n == 0),  # type: ignore[attr-defined]
        "underserved_categories": underserved,
        "geographic_gaps": [{"state": s.title(), "unmet_requests": n} for s, n in gaps.most_common()],
        "common_requirements": events.requirements_summary(),
        "missing_vendor_info": {f: v["missing"] for f, v in quality["completeness"].items()},  # type: ignore[attr-defined]
        "outdated_profiles": quality["outdated_profiles"]["count"],  # type: ignore[index]
    }
