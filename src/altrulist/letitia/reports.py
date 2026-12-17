"""Funnel dashboard, milestone and growth reports. Read-only; measures outcomes, not outreach volume."""

from __future__ import annotations

import time
from collections import Counter

from altrulist.letitia.funnel import _RANK, FLOW, TRIAL_MONTHS, ProspectDB, Stage

MILESTONES = (100, 250, 500, 1000, 2500)
PRICE_MONTHLY = 5.0   # proposed; pending owner confirmation (public site currently says $49/yr)
PRICE_ANNUAL = 50.0
DEFAULT_CONVERSION_ASSUMPTION = 0.20  # an ASSUMPTION for projections only; replace with real data


def _reached(db: ProspectDB, ptype: str) -> Counter:
    """Count of prospects that have reached each stage or beyond (ignores exit states)."""
    c: Counter = Counter()
    for p in db.all(ptype):
        rows = db.db.execute("SELECT DISTINCT to_stage FROM events WHERE prospect_id=?", (p.id,))
        best = max((_RANK[Stage(r[0])] for r in rows if Stage(r[0]) in _RANK), default=0)
        for s in FLOW[: best + 1]:
            c[s] += 1
    return c


def _rate(a: int, b: int) -> float | None:
    return round(a / b, 3) if b else None


def funnel_report(db: ProspectDB, *, today: str | None = None,
                  conversion_assumption: float = DEFAULT_CONVERSION_ASSUMPTION) -> dict:
    today = today or time.strftime("%Y-%m-%d", time.gmtime())
    v = _reached(db, "vendor")
    n = _reached(db, "nonprofit")
    vend = db.all("vendor")
    current = Counter(p.stage.value for p in vend)
    sources = Counter(p.acquisition_source or "unknown" for p in vend if p.stage in
                      (Stage.REGISTERED, Stage.LISTING_COMPLETED, Stage.ACTIVE_FOUNDING_MEMBER,
                       Stage.TRIAL_EXPIRING, Stage.CONVERTED))
    trials = sorted((p.trial_end, p.organization, p.id) for p in vend
                    if p.stage in (Stage.ACTIVE_FOUNDING_MEMBER, Stage.TRIAL_EXPIRING) and p.trial_end)
    active = [p for p in vend if p.stage in (Stage.ACTIVE_FOUNDING_MEMBER, Stage.TRIAL_EXPIRING)]
    converted = [p for p in vend if p.stage is Stage.CONVERTED]
    actual = sum(PRICE_ANNUAL / 12 if p.plan == "annual" else PRICE_MONTHLY for p in converted)
    potential = len(active) * conversion_assumption * PRICE_ANNUAL / 12
    return {
        "primary_metrics": {
            "registrations": v[Stage.REGISTERED], "completed_listings": v[Stage.LISTING_COMPLETED],
            "registration_rate_of_contacted": _rate(v[Stage.REGISTERED], v[Stage.CONTACTED]),
            "listing_completion_rate": _rate(v[Stage.LISTING_COMPLETED], v[Stage.REGISTERED]),
        },
        "vendor_funnel_reached": {s.value: v[s] for s in FLOW},
        "vendor_current_stage": dict(current),
        "nonprofit_funnel_reached": {s.value: n[s] for s in FLOW if s.value not in
                                     {"listing_completed", "active_founding_member",
                                      "trial_expiring", "converted"}},
        "response_rate": _rate(v[Stage.RESPONDED], v[Stage.CONTACTED]),
        "approved_outreach": v[Stage.APPROVED], "drafted": v[Stage.DRAFTED],
        "active_founding_members": len(active),
        "trial_expirations": [{"date": d, "organization": o, "id": i,
                               "days_left": _days_between(today, d)} for d, o, i in trials],
        "paid_conversions": {"actual": len(converted),
                             "potential_if_assumption": round(len(active) * conversion_assumption, 1),
                             "assumed_rate": conversion_assumption, "assumption_is_unverified": True},
        "recurring_revenue_monthly": {"actual": round(actual, 2), "projected_potential": round(potential, 2)},
        "registrations_by_source": dict(sources),
        "trial_months": TRIAL_MONTHS,
    }


def _days_between(a: str, b: str) -> int:
    f = lambda s: time.mktime(time.strptime(s, "%Y-%m-%d"))
    return round((f(b) - f(a)) / 86400)


def coverage(db: ProspectDB) -> dict:
    snap = db.snapshot
    out: dict = {"snapshot": snap is not None}
    if snap is None:
        return out
    cats = Counter(c for li in snap.listings for c in li.categories)
    states = Counter(li.region for li in snap.listings if li.region)
    names = {c.name for c in snap.categories}
    pipe_cat = Counter(p.category for p in db.all("vendor") if p.category and p.stage in
                       (Stage.QUALIFIED, Stage.DRAFTED, Stage.APPROVED))
    out.update(
        listings=len(snap.listings),
        empty_categories=sorted(names - set(cats)),
        thin_categories=sorted(c for c, k in cats.items() if k <= 2),
        listings_missing_region=sum(1 for li in snap.listings if not li.region),
        listings_missing_website=sum(1 for li in snap.listings if not li.website),
        states_covered=dict(states.most_common()),
        categories=dict(cats.most_common()),
        recruitment_targets=[{"category": c, "listings": cats.get(c, 0), "in_pipeline": pipe_cat.get(c, 0)}
                             for c in sorted(names, key=lambda c: (cats.get(c, 0), c))[:15]],
    )
    return out


def milestone_report(db: ProspectDB, *, listings: int | None = None) -> dict:
    if listings is None:
        listings = len(db.snapshot.listings) if db.snapshot else 0
    nxt = next((m for m in MILESTONES if listings < m), None)
    return {
        "vendor_listings": listings,
        "milestones": [{"target": m, "reached": listings >= m,
                        "remaining": max(0, m - listings)} for m in MILESTONES],
        "next_milestone": nxt,
        "progress_to_next": round(listings / nxt, 3) if nxt else 1.0,
        # tracked separately; values are manually recorded (python -m altrulist.letitia metric ...)
        "nonprofit_registrations": db.latest_metric("nonprofit_registrations"),
        "website_visits_monthly": db.latest_metric("website_visits_monthly"),
        "note": "Nonprofit participation and traffic are separate metrics; None = not yet recorded.",
    }


def render_text(rep: dict) -> str:
    pm = rep["primary_metrics"]
    L = ["LETITIA FOUNDING-MEMBER FUNNEL (outcomes first)",
         f"  Registrations: {pm['registrations']}   Completed listings: {pm['completed_listings']}",
         f"  Registration rate (of contacted): {pm['registration_rate_of_contacted']}   "
         f"Listing completion rate: {pm['listing_completion_rate']}",
         f"  Active founding members: {rep['active_founding_members']}   "
         f"Paid conversions: {rep['paid_conversions']['actual']}",
         f"  Recurring revenue/mo: actual ${rep['recurring_revenue_monthly']['actual']}  "
         f"projected ${rep['recurring_revenue_monthly']['projected_potential']} (assumption-based)",
         "  Vendor funnel (reached stage):"]
    L += [f"    {k}: {v}" for k, v in rep["vendor_funnel_reached"].items()]
    for t in rep["trial_expirations"]:
        L.append(f"  Trial ends {t['date']} ({t['days_left']}d): {t['organization']}")
    return "\n".join(L)
