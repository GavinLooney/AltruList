"""Shared research intelligence for Truly and (later) Letitia.

* ProposalQueue: suggested listing improvements derived from cited research. NOTHING here writes to
  WordPress. A proposal needs a named human approver and, even when approved, only appears in an
  owner-facing change list.
* ExternalLeads: relevant providers found outside the directory. They are labelled external,
  never presented as AltruList members, and are only recorded for Letitia's future recruitment
  pipeline (no outreach is implemented).
* Simulated (fixture) evidence is never queued or recorded: tests must not look like findings.
"""

from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from ..directory.models import Listing
from ..letitia import ProposedUpdate, ResearchFinding
from .models import ResearchFact
from .safety import host_of, registrable

_PROV = {"official": "vendor_website", "independent": "third_party_review",
         "customer_opinion": "third_party_review", "unverified_claim": "vendor_website"}


def _norm_domain(url: str) -> str:
    return registrable(host_of(url if "://" in url else "https://" + url))


@dataclass
class QueuedProposal:
    id: int
    update: ProposedUpdate
    reason: str
    created: str

    def to_dict(self) -> dict[str, object]:
        return {"id": self.id, "listing_id": self.update.listing_id, "status": self.update.status,
                "approved_by": self.update.approved_by, "reason": self.reason, "created": self.created,
                "findings": [dict(f.__dict__) for f in self.update.findings]}


class ProposalQueue:
    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self.path = Path(path) if path else None
        self.items: list[QueuedProposal] = []
        self._lock = threading.Lock()
        if self.path and self.path.exists():
            try:
                for d in json.loads(self.path.read_text(encoding="utf-8")):
                    u = ProposedUpdate(d["listing_id"], tuple(ResearchFinding(**f) for f in d["findings"]),
                                       d["status"], d.get("approved_by", ""))
                    self.items.append(QueuedProposal(d["id"], u, d.get("reason", ""), d.get("created", "")))
            except (OSError, ValueError, TypeError, KeyError):
                self.items = []

    def _save(self) -> None:
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps([i.to_dict() for i in self.items], indent=1), encoding="utf-8")
            os.replace(tmp, self.path)

    def propose_from_research(self, listing: Listing, facts: list[ResearchFact], *, simulated: bool,
                              contacts_found: int = 0, today: date | None = None) -> QueuedProposal | None:
        """Turn cited, non-simulated research into ONE pending proposal per listing (deduped)."""
        if simulated:
            return None
        findings: list[ResearchFinding] = []
        seen = {(f.field, f.value) for i in self.items if i.update.listing_id == listing.id for f in i.update.findings}
        for f in facts:
            if f.source_type not in _PROV or f.topic not in ("credentials", "leadership", "services", "pricing",
                                                              "coverage", "clients"):
                continue
            if f.confidence == "low" or not f.evidence_url.startswith(("http://", "https://")):
                continue
            field_name = {"credentials": "credential", "leadership": "leadership", "services": "specialty",
                          "pricing": "pricing", "coverage": "service_area", "clients": "nonprofit_experience"}[f.topic]
            key = (field_name, f.text)
            if key in seen:
                continue
            seen.add(key)
            findings.append(ResearchFinding(listing.id, field_name, f.text, f.evidence_url, f.retrieved_on,
                                            _PROV[f.source_type], "unverified"))
        if not findings:
            return None
        with self._lock:
            q = QueuedProposal(max((i.id for i in self.items), default=0) + 1,
                               ProposedUpdate(listing.id, tuple(findings[:12])),
                               f"Research found {len(findings)} cited item(s) not on the listing; human review needed.",
                               (today or date.today()).isoformat())
            self.items.append(q)
            self._save()
            return q

    def get(self, pid: int) -> QueuedProposal | None:
        return next((i for i in self.items if i.id == pid), None)

    def approve(self, pid: int, reviewer: str) -> bool:
        q = self.get(pid)
        if q is None:
            return False
        q.update.approve(reviewer)  # raises ValueError without a named reviewer
        self._save()
        return True

    def reject(self, pid: int, reviewer: str) -> bool:
        q = self.get(pid)
        if q is None or not reviewer.strip():
            return False
        q.update.reject(reviewer)
        self._save()
        return True

    def pending(self) -> list[QueuedProposal]:
        return [i for i in self.items if i.update.status == "pending_approval"]

    def owner_change_list(self) -> list[dict[str, object]]:
        """Approved suggestions for the OWNER to apply by hand in WordPress. Nothing is written."""
        return [i.to_dict() for i in self.items if i.update.applicable]

    def summary(self) -> dict[str, object]:
        c: dict[str, int] = {}
        for i in self.items:
            c[i.update.status] = c.get(i.update.status, 0) + 1
        return {"total": len(self.items), "by_status": c, "pending": len(self.pending())}


@dataclass
class ExternalLead:
    name: str
    website: str
    source_url: str
    category: str
    region: str
    discovered_on: str
    reason: str
    status: str = "new"  # new | reviewed | dismissed  (never "contacted": outreach is not implemented)
    simulated: bool = False


@dataclass
class ExternalLeads:
    path: str | os.PathLike[str] | None = None
    leads: list[ExternalLead] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._p = Path(self.path) if self.path else None
        if self._p and self._p.exists():
            try:
                self.leads = [ExternalLead(**d) for d in json.loads(self._p.read_text(encoding="utf-8"))]
            except (OSError, ValueError, TypeError):
                self.leads = []

    def _save(self) -> None:
        if self._p:
            self._p.parent.mkdir(parents=True, exist_ok=True)
            self._p.write_text(json.dumps([x.__dict__ for x in self.leads], indent=1), encoding="utf-8")

    def record(self, lead: ExternalLead, listings: list[Listing]) -> bool:
        """Add a lead unless it is already a listing or already recorded (by domain)."""
        dom = _norm_domain(lead.website or lead.source_url)
        if not dom:
            return False
        if any(x.website and _norm_domain(x.website) == dom for x in listings):
            return False
        name = re.sub(r"\W+", "", lead.name.lower())
        if any(re.sub(r"\W+", "", x.name.lower()) == name for x in listings):
            return False
        if any(_norm_domain(e.website or e.source_url) == dom for e in self.leads):
            return False
        self.leads.append(lead)
        self._save()
        return True

    def priorities(self) -> list[dict[str, object]]:
        """For Letitia: external providers grouped by category/region (no contact details held)."""
        c: dict[tuple[str, str], int] = {}
        for x in self.leads:
            if x.status == "new" and not x.simulated:
                c[(x.category, x.region)] = c.get((x.category, x.region), 0) + 1
        return [{"category": k[0], "region": k[1], "external_providers_found": n}
                for k, n in sorted(c.items(), key=lambda t: -t[1])]
