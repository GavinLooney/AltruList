"""Verification applications: a provider asks for an evidence-reviewed badge; a human decides.

Flow: provider submits evidence (credential, nonprofit experience, specialty, service area,
leadership; each with a public evidence URL) -> application is PENDING -> a named reviewer opens
each evidence link and approves or rejects -> approval creates an approved ProposedUpdate in the
ProposalQueue, which is the only input to badges (verification.badges_from_queue). Paying, having
a featured listing or asserting something never earns a badge, and nothing is written to WordPress.
The applicant's email is kept only in the applications file (never in directory data or caches).
"""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from ..letitia import ProposedUpdate, ResearchFinding
from ..research.shared import ProposalQueue, QueuedProposal
from .verification import BADGE_FIELDS

MAX_ITEMS = 8
MAX_OPEN_PER_LISTING = 1
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,24}$")


class ApplicationError(ValueError):
    pass


@dataclass
class Application:
    id: str
    listing_id: int
    email: str
    items: list[dict[str, str]]
    submitted: str
    status: str = "pending"  # pending | approved | rejected
    reviewer: str = ""
    decision_note: str = ""
    proposal_id: int | None = None
    public: dict[str, Any] = field(default_factory=dict)


class VerificationApplications:
    def __init__(self, path: str | os.PathLike[str] | None, proposals: ProposalQueue) -> None:
        self.path = Path(path) if path else None
        self.proposals = proposals
        self.items: list[Application] = []
        self._lock = threading.Lock()
        if self.path and self.path.exists():
            try:
                self.items = [Application(**d) for d in json.loads(self.path.read_text(encoding="utf-8"))]
            except (OSError, ValueError, TypeError):
                self.items = []

    def _save(self) -> None:
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps([asdict(i) for i in self.items], indent=1), encoding="utf-8")
            os.replace(tmp, self.path)

    def submit(self, listing_id: object, email: object, items: object, known_ids: set[int],
               today: date | None = None) -> Application:
        if not isinstance(listing_id, int) or isinstance(listing_id, bool) or listing_id not in known_ids:
            raise ApplicationError("We couldn't find that listing.")
        if not isinstance(email, str) or not _EMAIL.match(email.strip()):
            raise ApplicationError("A valid contact email is required so a reviewer can follow up.")
        if not isinstance(items, list) or not 1 <= len(items) <= MAX_ITEMS:
            raise ApplicationError(f"Provide between 1 and {MAX_ITEMS} items with evidence.")
        clean: list[dict[str, str]] = []
        for it in items:
            if not isinstance(it, dict):
                raise ApplicationError("Each item must have a type, a description and an evidence link.")
            f, v, u = (str(it.get(k, "")).strip() for k in ("field", "value", "evidence_url"))
            if f not in BADGE_FIELDS:
                raise ApplicationError(f"Item type must be one of: {', '.join(sorted(BADGE_FIELDS))}.")
            if not 3 <= len(v) <= 300:
                raise ApplicationError("Describe each item in 3 to 300 characters.")
            if not re.match(r"^https?://[^\s]{4,300}$", u):
                raise ApplicationError("Each item needs a public evidence link (https://…).")
            clean.append({"field": f, "value": v, "evidence_url": u})
        with self._lock:
            if sum(1 for a in self.items if a.listing_id == listing_id and a.status == "pending") >= MAX_OPEN_PER_LISTING:
                raise ApplicationError("An application for this listing is already under review.")
            a = Application("app_" + secrets.token_urlsafe(8), listing_id, email.strip().lower(), clean,
                            (today or date.today()).isoformat())
            self.items.append(a)
            self._save()
            return a

    def pending(self) -> list[Application]:
        return [a for a in self.items if a.status == "pending"]

    def _get(self, app_id: str) -> Application | None:
        return next((a for a in self.items if a.id == app_id), None)

    def approve(self, app_id: str, reviewer: str, today: date | None = None) -> bool:
        """The reviewer attests they opened every evidence link. Creates an APPROVED proposal."""
        if not reviewer.strip():
            raise ApplicationError("A named reviewer is required.")
        with self._lock:
            a = self._get(app_id)
            if a is None or a.status != "pending":
                return False
            d = (today or date.today()).isoformat()
            findings = tuple(ResearchFinding(a.listing_id, i["field"], i["value"], i["evidence_url"], d,
                                             "vendor_website", "verified_by_human") for i in a.items)
            q = QueuedProposal(max((p.id for p in self.proposals.items), default=0) + 1,
                               ProposedUpdate(a.listing_id, findings),
                               "Provider verification application; evidence links reviewed by a human.", d)
            q.update.approve(reviewer)
            self.proposals.items.append(q)
            self.proposals._save()
            a.status, a.reviewer, a.proposal_id = "approved", reviewer.strip(), q.id
            self._save()
            return True

    def reject(self, app_id: str, reviewer: str, note: str = "") -> bool:
        if not reviewer.strip():
            raise ApplicationError("A named reviewer is required.")
        with self._lock:
            a = self._get(app_id)
            if a is None or a.status != "pending":
                return False
            a.status, a.reviewer, a.decision_note = "rejected", reviewer.strip(), note[:300]
            self._save()
            return True

    def summary(self) -> dict[str, object]:
        c: dict[str, int] = {}
        for a in self.items:
            c[a.status] = c.get(a.status, 0) + 1
        return {"total": len(self.items), "by_status": c}
