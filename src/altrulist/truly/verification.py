"""Evidence-based verified badges and an optional, bounded recommendation advantage.

A badge is earned ONLY by findings a named human reviewer approved (research proposals with a
source URL). Paid/featured status is never an input. The advantage is OFF by default (0.0), is
capped at MAX_ADVANTAGE, and can only reorder providers that already qualify on service fit.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

MAX_ADVANTAGE = 0.10
BADGE_FIELDS = {"credential", "nonprofit_experience", "leadership", "service_area", "specialty"}
EVIDENCE_REVIEWED = "evidence_reviewed"


@dataclass(frozen=True)
class BadgeItem:
    field: str
    value: str
    source_url: str
    reviewer: str


@dataclass(frozen=True)
class Badge:
    level: str  # "none" | "evidence_reviewed"
    items: tuple[BadgeItem, ...] = ()

    @property
    def label(self) -> str:
        return ("Evidence reviewed by AltruList: " + ", ".join(sorted({i.field.replace("_", " ") for i in self.items}))
                if self.level == EVIDENCE_REVIEWED else "")


def badges_from_queue(queue: object) -> dict[int, Badge]:
    out: dict[int, list[BadgeItem]] = {}
    for q in getattr(queue, "items", []):
        u = q.update
        if u.status != "approved" or not u.approved_by.strip():
            continue
        for f in u.findings:
            if f.field in BADGE_FIELDS and str(f.source_url).startswith(("http://", "https://")):
                out.setdefault(u.listing_id, []).append(BadgeItem(f.field, f.value, f.source_url, u.approved_by))
    return {lid: Badge(EVIDENCE_REVIEWED, tuple(items)) for lid, items in out.items()}


def clamp_advantage(v: float) -> float:
    return max(0.0, min(float(v), MAX_ADVANTAGE))


def apply_advantage(recs: list, badges: dict[int, Badge], advantage: float) -> list:
    """Re-rank: badge holders that already qualify get +advantage (bounded). Others unchanged."""
    adv = clamp_advantage(advantage)
    if adv <= 0 or not badges:
        return recs
    out = []
    for r in recs:
        b = badges.get(r.listing.id)
        if b and b.level == EVIDENCE_REVIEWED and r.qualification in ("core", "category"):
            r = replace(r, score=round(min(1.0, r.score + adv), 3),
                        reasons=(*r.reasons, f"{b.label} [AltruList review]"))
        out.append(r)
    return sorted(out, key=lambda r: -r.score)
