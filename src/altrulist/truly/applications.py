"""Verification applications: a provider asks for an evidence-reviewed badge; a human decides.

Lifecycle: submitted (PENDING) -> identity signals computed -> a named reviewer opens every evidence
link and APPROVES (badge valid for VALID_DAYS) or REJECTS -> before expiry the provider may RENEW
(a new application; approval replaces the old one) -> an admin may REVOKE at any time with a reason.
Every step is appended to the application's audit history (and to the hash-chained audit log when one
is supplied). Badges are derived on demand from approved, unexpired, unrevoked applications, so expiry
and revocation take effect immediately. Paying, featured status or assertions never earn a badge, and
nothing is written to WordPress. The applicant's email is kept only in the applications file.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ..research.safety import registrable
from .verification import BADGE_FIELDS, EVIDENCE_REVIEWED, Badge, BadgeItem

MAX_ITEMS = 8
MAX_PENDING_PER_LISTING = 3
VALID_DAYS = 365
RENEW_WINDOW_DAYS = 60
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,24}$")
FREE_MAIL = {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "aol.com", "icloud.com", "proton.me",
             "protonmail.com", "live.com", "msn.com"}
# Third-party hosts that can hold public records. A match is a hint for the reviewer, never proof.
REGISTRY_HINTS = ("irs.gov", "cfre.org", "afpglobal.org", "guidestar.org", "candid.org", "sos.", "linkedin.com")


class ApplicationError(ValueError):
    pass


@dataclass
class Application:
    id: str
    listing_id: int
    email: str
    items: list[dict[str, str]]
    submitted: str
    status: str = "pending"  # pending | approved | rejected | revoked | superseded
    reviewer: str = ""
    decision_note: str = ""
    approved_on: str = ""
    expires_on: str = ""
    renewal_of: str = ""
    identity: list[dict[str, str]] = field(default_factory=list)
    history: list[dict[str, str]] = field(default_factory=list)


def _dom(url: str) -> str:
    return registrable((urlparse(url).hostname or "").lower())


def identity_signals(a: Application, website: str, listing_name: str,
                     page_text: Callable[[str], str | None] | None = None) -> list[dict[str, str]]:
    """Advisory checks that the evidence plausibly belongs to THIS business. The reviewer decides."""
    out: list[dict[str, str]] = []
    site = _dom(website) if website else ""
    ed = registrable(a.email.rsplit("@", 1)[-1].lower())
    if not site:
        out.append({"check": "listing_website", "result": "unknown", "note": "The listing has no website to compare against."})
    elif ed in FREE_MAIL:
        out.append({"check": "applicant_email", "result": "warn",
                    "note": "Applicant used a free email provider; confirm identity another way (e.g. reply from the listed contact)."})
    elif ed == site:
        out.append({"check": "applicant_email", "result": "pass", "note": f"Email domain matches the listing website ({site})."})
    else:
        out.append({"check": "applicant_email", "result": "mismatch",
                    "note": f"Email domain ({ed}) differs from the listing website ({site})."})
    toks = [t for t in re.findall(r"[a-z0-9]+", listing_name.lower()) if len(t) > 3][:4]
    for it in a.items:
        d, url = _dom(it["evidence_url"]), it["evidence_url"]
        if site and d == site:
            res, note = "pass", "Evidence is hosted on the business's own website (a claim, not independent proof)."
        elif any(h in (urlparse(url).hostname or "") for h in REGISTRY_HINTS):
            res, note = "review", "Third-party registry/record: open it and confirm the BUSINESS NAME and the item match."
        else:
            res, note = "review", f"Evidence on {d or 'unknown host'}: confirm it concerns this business."
        if page_text is not None:
            try:
                txt = (page_text(url) or "").lower()
            except Exception:  # noqa: BLE001 - fetch failures are just 'unknown'
                txt = ""
            if txt:
                hit = bool(toks) and all(t in txt for t in toks[:2])
                res, note = ("pass" if hit else "mismatch",
                             note + (" The business name appears on the page." if hit else " The business name was NOT found on the page."))
        out.append({"check": f"evidence:{it['field']}", "result": res, "note": note})
    return out


class VerificationApplications:
    def __init__(self, path: str | os.PathLike[str] | None, audit: Any = None, *,
                 valid_days: int = VALID_DAYS) -> None:
        self.path = Path(path) if path else None
        self.audit = audit  # optional hash-chained AuditLog
        self.valid_days = valid_days
        self.items: list[Application] = []
        self._lock = threading.Lock()
        if self.path and self.path.exists():
            try:
                self.items = [Application(**d) for d in json.loads(self.path.read_text(encoding="utf-8"))]
            except (OSError, ValueError, TypeError):
                self.items = []

    # ---- internals -------------------------------------------------------------------------
    def _save(self) -> None:
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps([asdict(i) for i in self.items], indent=1), encoding="utf-8")
            os.replace(tmp, self.path)

    def _log(self, a: Application, actor: str, action: str, note: str = "", today: date | None = None) -> None:
        d = (today or date.today()).isoformat()
        a.history.append({"date": d, "actor": actor[:60], "action": action, "note": note[:300]})
        if self.audit is not None:
            self.audit.record(a.id, f"verification.{action}"[:40], a.listing_id, action, f"{actor[:40]}: {note[:100]}", "admin")

    def _get(self, app_id: str) -> Application | None:
        return next((a for a in self.items if a.id == app_id), None)

    def effective_status(self, a: Application, today: date | None = None) -> str:
        if a.status == "approved" and a.expires_on and (today or date.today()).isoformat() > a.expires_on:
            return "expired"
        return a.status

    # ---- applicant side ----------------------------------------------------------------------
    def submit(self, listing_id: object, email: object, items: object, known_ids: set[int],
               today: date | None = None, *, website: str = "", name: str = "",
               page_text: Callable[[str], str | None] | None = None) -> Application:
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
        today = today or date.today()
        with self._lock:
            prior = [a for a in self.items if a.listing_id == listing_id]
            # A cap (not a single slot) so a stranger's junk application cannot lock the real owner out.
            if sum(1 for a in prior if a.status == "pending") >= MAX_PENDING_PER_LISTING:
                raise ApplicationError("Several applications for this listing are already under review. "
                                       "Please try again after a reviewer has processed them.")
            renew = next((a for a in prior if a.status == "approved"), None)
            if renew is not None and a_days_left(renew, today) > RENEW_WINDOW_DAYS:
                raise ApplicationError("This listing is already verified. You can renew within "
                                       f"{RENEW_WINDOW_DAYS} days of the expiry date ({renew.expires_on}).")
            a = Application("app_" + secrets.token_urlsafe(8), listing_id, email.strip().lower(), clean,
                            today.isoformat(), renewal_of=renew.id if renew else "")
            a.identity = identity_signals(a, website, name, page_text)
            self._log(a, "applicant", "renewal_submitted" if renew else "submitted", "", today)
            self.items.append(a)
            self._save()
            return a

    # ---- reviewer side -----------------------------------------------------------------------
    def pending(self) -> list[Application]:
        return [a for a in self.items if a.status == "pending"]

    def approve(self, app_id: str, reviewer: str, today: date | None = None, *, evidence_checked: bool = False,
                identity_note: str = "") -> bool:
        """The reviewer attests they opened every evidence link (and, if identity signals show a
        mismatch or warning, explains why the evidence still belongs to this business)."""
        if not reviewer.strip():
            raise ApplicationError("A named reviewer is required.")
        if not evidence_checked:
            raise ApplicationError("Confirm that you opened and checked every evidence link.")
        today = today or date.today()
        with self._lock:
            a = self._get(app_id)
            if a is None or a.status != "pending":
                return False
            flagged = [s for s in a.identity if s["result"] in ("mismatch", "warn")]
            if flagged and len(identity_note.strip()) < 10:
                raise ApplicationError("Identity checks raised flags (" + "; ".join(s["check"] for s in flagged)
                                       + "). Add a note explaining how you confirmed the evidence belongs to this business.")
            for old in self.items:
                if old.listing_id == a.listing_id and old.status == "approved":
                    old.status = "superseded"
                    self._log(old, reviewer, "superseded", f"by {a.id}", today)
            a.status, a.reviewer = "approved", reviewer.strip()
            a.approved_on, a.expires_on = today.isoformat(), (today + timedelta(days=self.valid_days)).isoformat()
            a.decision_note = identity_note[:300]
            self._log(a, reviewer, "approved", identity_note or "evidence checked", today)
            self._save()
            return True

    def reject(self, app_id: str, reviewer: str, note: str = "", today: date | None = None) -> bool:
        if not reviewer.strip():
            raise ApplicationError("A named reviewer is required.")
        with self._lock:
            a = self._get(app_id)
            if a is None or a.status != "pending":
                return False
            a.status, a.reviewer, a.decision_note = "rejected", reviewer.strip(), note[:300]
            self._log(a, reviewer, "rejected", note, today)
            self._save()
            return True

    def revoke(self, listing_id: int, reviewer: str, reason: str, today: date | None = None) -> bool:
        if not reviewer.strip() or len(reason.strip()) < 5:
            raise ApplicationError("A named reviewer and a reason are required to revoke a badge.")
        with self._lock:
            a = next((x for x in self.items if x.listing_id == listing_id and x.status == "approved"), None)
            if a is None:
                return False
            a.status, a.decision_note = "revoked", reason[:300]
            self._log(a, reviewer, "revoked", reason, today)
            self._save()
            return True

    def recheck_identity(self, app_id: str, website: str, name: str,
                         page_text: Callable[[str], str | None] | None) -> bool:
        with self._lock:
            a = self._get(app_id)
            if a is None:
                return False
            a.identity = identity_signals(a, website, name, page_text)
            self._save()
            return True

    # ---- outputs -----------------------------------------------------------------------------
    def badges(self, today: date | None = None) -> dict[int, Badge]:
        """Valid badges only: approved by a named human, not expired, not revoked."""
        out: dict[int, Badge] = {}
        for a in self.items:
            if self.effective_status(a, today) == "approved":
                out[a.listing_id] = Badge(EVIDENCE_REVIEWED, tuple(
                    BadgeItem(i["field"], i["value"], i["evidence_url"], a.reviewer) for i in a.items))
        return out

    def public(self, listing_id: int, today: date | None = None) -> dict[str, Any]:
        """What the public may see: status, dates and the cited items. Never the applicant's email."""
        recs = [a for a in self.items if a.listing_id == listing_id]
        cur = next((a for a in recs if self.effective_status(a, today) == "approved"), None)
        if cur is None:
            last = recs[-1] if recs else None
            st = self.effective_status(last, today) if last else "none"
            return {"verified": False, "status": st if st in ("expired", "revoked") else "none"}
        return {"verified": True, "status": "approved", "since": cur.approved_on, "until": cur.expires_on,
                "label": f"Evidence reviewed by AltruList (valid until {cur.expires_on})",
                "items": [{"field": i["field"], "value": i["value"], "source_url": i["evidence_url"]} for i in cur.items]}

    def expiring(self, within_days: int = RENEW_WINDOW_DAYS, today: date | None = None) -> list[Application]:
        t = today or date.today()
        return [a for a in self.items if a.status == "approved" and 0 <= a_days_left(a, t) <= within_days]

    def summary(self, today: date | None = None) -> dict[str, object]:
        c: dict[str, int] = {}
        for a in self.items:
            s = self.effective_status(a, today)
            c[s] = c.get(s, 0) + 1
        return {"total": len(self.items), "by_status": c, "expiring_soon": len(self.expiring(today=today))}


def a_days_left(a: Application, today: date) -> int:
    return (date.fromisoformat(a.expires_on) - today).days if a.expires_on else 0
