"""Grounding checks.

Layered defence against hallucinated vendor claims (capitalised-word checks alone are not enough):

1. STRUCTURAL: the language model never writes vendor-specific text. Vendor names, categories,
   locations, quotes, ratings, links and every "why it fits" sentence are rendered by code from
   directory data and carry a provenance label. The model only writes a short generic intro.
2. VALIDATION of that intro (``validate_intro``): no digits, URLs, emails, phones, markup,
   listing names, or claim language (best, certified, guaranteed, affordable, reviews ...).
3. AUDIT of the final reply (``audit_reply``): every URL must belong to a shown listing or a
   verified site page; no emails/phones; the generic parts never name a listing.
4. The model never receives vendor text, so vendor-written content cannot inject instructions.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

_URL = re.compile(r"(?:https?://|www\.)[^\s)>\]]+", re.IGNORECASE)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?<!\w)(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}(?!\d)")
_MARKUP = re.compile(r"[\[\]{}<>`*#|\\]")
CLAIM_WORDS = re.compile(
    r"\b(best|top[- ]rated|leading|guarantee[sd]?|certified|award\w*|accredited|licensed|trusted|"
    r"proven|expert|experts|experienced|reputable|affordable|cheap|inexpensive|discount\w*|"
    r"reliable|recommended|highest|number one|years?|rated|reviews?|ratings?|verified|vetted|"
    r"qualified|speciali[sz]\w*|renowned|famous|popular|award-winning|free)\b", re.IGNORECASE)
MAX_INTRO_CHARS = 400


def _names_in(text: str, names: Iterable[str], min_len: int = 4) -> list[str]:
    low = text.lower()
    out = []
    for n in names:
        nl = n.lower().strip()
        if len(nl) >= min_len and re.search(rf"(?<![a-z0-9]){re.escape(nl)}(?![a-z0-9])", low):
            out.append(n)
    return out


def validate_intro(text: str, all_names: Iterable[str]) -> str | None:
    """Return the cleaned intro if it is safe to show, else None (caller uses a template)."""
    t = " ".join((text or "").split())
    if not t or len(t) > MAX_INTRO_CHARS:
        return None
    if re.search(r"\d", t) or _URL.search(t) or _EMAIL.search(t) or _PHONE.search(t):
        return None
    if _MARKUP.search(t) or CLAIM_WORDS.search(t):
        return None
    if len(re.findall(r"[.!?](?:\s|$)", t)) > 3:
        return None
    if _names_in(t, all_names, min_len=3):
        return None
    return t


def _digits(s: str) -> str:
    d = re.sub(r"\D", "", s)
    return d[1:] if len(d) == 11 and d.startswith("1") else d


def audit_reply(text: str, *, intro: str, allowed_urls: Iterable[str],
                shown_names: Iterable[str], all_names: Iterable[str],
                allowed_contacts: Iterable[str] = ()) -> list[str]:
    """Return a list of violations (empty = reply is acceptable).

    `allowed_contacts` are PUBLIC BUSINESS contact values (emails / phone numbers) that came from a
    retrieved, cited company page. Any other email or phone number in a reply is a violation."""
    problems: list[str] = []
    allowed = {u.rstrip("/").lower() for u in allowed_urls}
    for u in _URL.findall(text):
        if u.rstrip("/.,;").rstrip("/").lower() not in allowed:
            problems.append(f"unexpected URL: {u[:60]}")
    ok = {c.lower() for c in allowed_contacts}
    ok_digits = {_digits(c) for c in ok if _digits(c)}
    if any(e.lower() not in ok for e in _EMAIL.findall(text)):
        problems.append("email address in reply")
    if any(_digits(p) not in ok_digits for p in _PHONE.findall(text)):
        problems.append("phone number in reply")
    shown = {n.lower() for n in shown_names}
    others = [n for n in all_names if n.lower() not in shown]
    for n in _names_in(intro, others, min_len=3):
        problems.append(f"intro names a listing that was not recommended: {n}")
    for n in _names_in(intro, shown_names, min_len=3):
        problems.append(f"intro names a vendor (vendor facts must be code-rendered): {n}")
    return problems
