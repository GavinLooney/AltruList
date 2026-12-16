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
