"""Letitia AI business-development assistant (Phase 1: compliance gates only).

Letitia is an INTERNAL assistant, not a public email identity. Any authorized message is sent
from Chris Looney's designated business account with his approved name, address and signature,
and replies return to his inbox. Facts used for personalization must come from recorded public
sources; never invent relationships or prior interactions.

Outbound messaging is disabled unless every gate passes: env flag, daily limit,
no emergency shutdown, not suppressed, and explicit human approval.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from altrulist.common import SafetyError, Settings, require_email_sending


class ProspectType(str, Enum):
    """Letitia pursues two audiences: vendors to list, and nonprofits to become customers."""

    VENDOR = "vendor"
    NONPROFIT = "nonprofit"


class ProspectStatus(str, Enum):
    NEW = "new"
    QUALIFIED = "qualified"
    DRAFTED = "drafted"
    APPROVED = "approved"
    CONTACTED = "contacted"
    UNSUBSCRIBED = "unsubscribed"


@dataclass
class Prospect:
    email: str
    organization: str
    prospect_type: ProspectType = ProspectType.VENDOR
    status: ProspectStatus = ProspectStatus.NEW
    approved_by: str | None = None
    # Public URLs backing every fact used for personalization (no invented facts).
    sources: list[str] = field(default_factory=list)


@dataclass
class SuppressionList:
    _emails: set[str] = field(default_factory=set)

    def add(self, email: str) -> None:
        self._emails.add(email.strip().lower())

    def __contains__(self, email: str) -> bool:
        return email.strip().lower() in self._emails


def approve(prospect: Prospect, approver: str) -> None:
    if not approver.strip():
        raise ValueError("An approver identity is required.")
    if not prospect.sources:
        raise ValueError("Prospect needs at least one recorded public source before approval.")
    prospect.approved_by = approver
    prospect.status = ProspectStatus.APPROVED


def check_can_send(
    settings: Settings, prospect: Prospect, suppression: SuppressionList, sent_today: int = 0
) -> None:
    """Raise SafetyError unless sending to this prospect is fully authorized."""
    require_email_sending(settings, sent_today)
    if not (settings.sender_name.strip() and settings.sender_email.strip()
            and settings.sender_signature.strip()):
        raise SafetyError("Approved sender name, email, and signature must be configured.")
    if prospect.email in suppression or prospect.status is ProspectStatus.UNSUBSCRIBED:
        raise SafetyError("Recipient is suppressed or unsubscribed.")
    if prospect.status is ProspectStatus.CONTACTED:
        raise SafetyError("Prospect already contacted (duplicate outreach blocked).")
    if prospect.status is not ProspectStatus.APPROVED or not prospect.approved_by:
        raise SafetyError("Human approval is required before sending.")


def recruitment_priorities(
    demand_rows: list[dict[str, object]],
    category_counts: dict[str, int],
    *,
    min_demand: int = 1,
) -> list[dict[str, object]]:
    """Rank vendor-recruitment targets from Truly's anonymous unmet-demand aggregates.

    Inputs are aggregates only (no user text or identities). ``demand_rows`` is
    ``EventLog.demand_priorities()``; ``category_counts`` is the directory's providers per
    category. A category with no providers weighs most; "out_of_area" demand points to a
    region where local vendors are missing. Output feeds Letitia's *vendor acquisition* track
    (prospect research only; contacting anyone still requires human approval).
    """
    by_cat: dict[str, dict[str, object]] = {}
    for row in demand_rows:
        cat = str(row["category"])
        n = int(row["count"])  # type: ignore[call-overload]
        if cat == "unclassified" or n < min_demand:
            continue
        entry = by_cat.setdefault(cat, {"category": cat, "demand": 0, "regions": {}, "reasons": {}})
        entry["demand"] = int(entry["demand"]) + n  # type: ignore[call-overload]
        region = str(row.get("region", "unspecified"))
        regions: dict[str, int] = entry["regions"]  # type: ignore[assignment]
        regions[region] = regions.get(region, 0) + n
        reasons: dict[str, int] = entry["reasons"]  # type: ignore[assignment]
        reasons[str(row["reason"])] = reasons.get(str(row["reason"]), 0) + n
    out = []
    for cat, e in by_cat.items():
        providers = category_counts.get(cat, 0)
        gap = 3.0 if providers == 0 else 2.0 if providers == 1 else 1.0
        regions = e["regions"]  # type: ignore[assignment]
        out.append({
            "category": cat, "unmet_demand": e["demand"], "current_providers": providers,
            "priority_score": round(int(e["demand"]) * gap, 2),  # type: ignore[call-overload]
            "top_regions": sorted(regions, key=lambda r: -regions[r])[:3],  # type: ignore[index]
            "reasons": e["reasons"], "track": "vendor_acquisition",
        })
    return sorted(out, key=lambda r: (-float(r["priority_score"]), str(r["category"])))  # type: ignore[arg-type]


# ---------------------------------------------------------------------------------------------
# Third responsibility: vendor intelligence and data quality (data model only; no research engine)
# ---------------------------------------------------------------------------------------------
from dataclasses import dataclass as _dc


@_dc(frozen=True)
class ResearchFinding:
    """One researched fact about an existing vendor. Every field is required: a finding without a
    source, date, provenance and verification status cannot be constructed."""
    listing_id: int
    field: str  # e.g. "credential", "pricing", "specialty", "service_area", "reputation"
    value: str
    source_url: str
    retrieved_on: str  # ISO date
    provenance: str  # vendor_website | public_record | third_party_review | directory_record
    verification: str  # unverified | corroborated | verified_by_human

    def __post_init__(self) -> None:
        if not all((self.field, self.value, self.source_url.startswith(("http://", "https://")),
                    self.retrieved_on, self.provenance, self.verification)):
            raise ValueError("A research finding needs a field, value, source URL, date, "
                             "provenance and verification status")


@_dc
class ProposedUpdate:
    """A suggested profile change. It does nothing until a human approves it, and approving it
    still never writes to WordPress automatically: it produces an owner-facing change list."""
    listing_id: int
    findings: tuple[ResearchFinding, ...]
    status: str = "pending_approval"  # pending_approval | approved | rejected
    approved_by: str = ""

    def approve(self, reviewer: str) -> None:
        if not reviewer.strip():
            raise ValueError("Approval requires a named human reviewer")
        self.status, self.approved_by = "approved", reviewer.strip()

    def reject(self, reviewer: str) -> None:
        self.status, self.approved_by = "rejected", reviewer.strip()

    @property
    def applicable(self) -> bool:
        return self.status == "approved" and bool(self.approved_by)


def data_quality_tasks(quality: dict[str, object], limit: int = 20) -> list[dict[str, object]]:
    """Research to-do list derived from the directory's own data-quality report (no outreach)."""
    tasks: list[dict[str, object]] = []
    for r in quality.get("outdated_profiles", {}).get("oldest", []):  # type: ignore[union-attr]
        tasks.append({"listing_id": r["id"], "name": r["name"], "task": "refresh_outdated_profile",
                      "detail": f"profile not updated for {r['months']} months"})
    return tasks[:limit]
