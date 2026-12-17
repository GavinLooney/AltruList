"""Public business contact model: selection, formatting, and anti-harvesting.

Rules (docs/SECURITY): a contact exists only if the company published it on a page we retrieved
(PublicContact.url). The WordPress API is never a source (visibility there is not authorization).
Nothing is guessed, inferred from a name, or pattern-completed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .models import PublicContact, ResearchFact

LEAD_TITLES = re.compile(r"founder|principal|president|managing (partner|director)|partner|ceo|chief|"
                         r"owner|executive director|director", re.IGNORECASE)
FUNDRAISING_TITLES = re.compile(r"campaign|development|philanthrop|fundrais|client|consult|advis|"
                                r"principal|partner|president|founder|managing", re.IGNORECASE)
_BULK = re.compile(r"\b(all|every|each|list of|export|spreadsheet|csv|database|bulk|dump|"
                   r"collect|compile|scrape|harvest)\b.{0,50}\b(e-?mails?|phone|numbers?|contacts?|"
                   r"addresses|contact (info|details|information))\b|"
                   r"\b(e-?mails?|phone numbers?|contacts?)\b.{0,40}\b(for|of|from)\b.{0,20}"
                   r"\b(all|every|each|the (top|first) (five|5|ten|10|\d+)|all of (them|these))\b", re.IGNORECASE)


def is_bulk_request(text: str) -> bool:
    return bool(_BULK.search(text or ""))


@dataclass
class ContactGuard:
    """Per-conversation limit on how many distinct companies' contact details are revealed."""
    max_companies: int = 3
    revealed: set[int] = field(default_factory=set)

    def allow(self, company_id: int) -> bool:
        if company_id in self.revealed:
            return True
        if len(self.revealed) >= self.max_companies:
            return False
        self.revealed.add(company_id)
        return True


@dataclass
class ContactPlan:
    company_id: int
    person: tuple[str, str, str] | None  # (name, title, url) from the company's own page
    channels: list[PublicContact]
    notes: list[str]
    complete: bool  # at least one published channel exists


_ORDER = {"booking": 0, "email": 1, "phone": 2, "form": 3, "address": 4}


def plan_contact(company_id: int, contacts: list[PublicContact], facts: list[ResearchFact],
                 need: str = "") -> ContactPlan:
    notes: list[str] = []
    people = [f for f in facts if f.topic == "leadership" and f.extra_dict().get("name")]
    best = None
    for f in people:
        title = f.extra_dict().get("title", "")
        score = (2 if FUNDRAISING_TITLES.search(title) else 0) + (1 if LEAD_TITLES.search(title) else 0)
        if best is None or score > best[0]:
            best = (score, f)
    person = None
    if best and best[0] > 0:
        d = best[1].extra_dict()
        person = (d["name"], d.get("title", ""), best[1].evidence_url)
    chans = sorted((c for c in contacts if c.kind in _ORDER), key=lambda c: _ORDER[c.kind])
    # keep one of each value, max 5
    seen, out = set(), []
    for c in chans:
        key = c.kind if c.kind in ("booking", "form") else c.value  # one scheduling link is enough
        if key not in seen:
            seen.add(key)
            out.append(c)
    if person:
        notes.append(f"{person[0]} ({person[1]}) is named on the company's own site. I did not find a "
                     "direct email or phone for that person, so use the company's general channel below "
                     "and mention the name.")
    elif people:
        notes.append("The site names people, but I couldn't tell who handles new nonprofit inquiries; "
                     "the general channel is the safest way in.")
    if not out:
        notes.append("I couldn't find a published email, phone number or booking link for this company.")
    return ContactPlan(company_id, person, out[:5], notes, bool(out))
