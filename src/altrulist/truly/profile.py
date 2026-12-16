"""Vendor intelligence profile and a SEPARATE, evidence-based credibility assessment.

Provenance vocabulary (used everywhere a fact is shown):
  PLATFORM  - recorded by AltruList itself (listing exists, last-updated date, review counts)
  REVIEWER  - written by reviewers/users (ratings)
  VENDOR    - written by the vendor in its listing; NOT independently verified by AltruList
No field in today's directory says that AltruList verified anything, so verification status
is always "not_available". Paid listing status (package/featured) is never ingested and
therefore cannot influence profiles, matching, or credibility.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from altrulist.directory import Listing

PLATFORM = "AltruList record"
REVIEWER = "reviewer-provided"
VENDOR = "vendor-provided (not verified by AltruList)"

NONPROFIT_RE = re.compile(r"\b(non-?profits?|charit(?:y|ies|able)|foundations?|501\(c\)|ngos?|"
                          r"philanthrop\w*|fundrais\w*|schools?|universit\w*|hospitals?)\b", re.IGNORECASE)
CREDENTIAL_RE = re.compile(
    r"\b(CFRE|ACFRE|CPA|CFP|CAP|MBA|PMP|APR|ISO ?\d{3,5})\b|"
    r"(?i:\b(B Corp|certified[^.,;]{0,40}|accredited[^.,;]{0,40}|licensed[^.,;]{0,40}|"
    r"award[- ]winning|awarded[^.,;]{0,40}|member of[^.,;]{0,50}))")
FOUNDED_RE = re.compile(r"\b(?:since|founded in|established in|in business since|est\.?)\s+"
                        r"((?:19|20)\d{2})\b", re.IGNORECASE)
PRICING_RE = re.compile(
    r"\b(pro bono|sliding[- ]scale|free (?:initial )?(?:consultation|consult|assessment)|"
    r"affordable|flat[- ](?:fees?|rates?)|hourly|retainers?|per[- ]project|nonprofit (?:rates?|"
    r"pricing|discounts?)|discounted|low[- ]cost|cost[- ]effective)\b", re.IGNORECASE)

STALE_MONTHS = 18
FRESH_MONTHS = 12
MIN_REVIEWS_MODERATE, MIN_REVIEWS_STRONG = 3, 10


@dataclass(frozen=True)
class ServiceEntry:
    category: str
    detail: str  # vendor-written specialty text for this category ("" if none)


@dataclass(frozen=True)
class VendorProfile:
    listing: Listing
    services: tuple[ServiceEntry, ...]
    nonprofit_claims: tuple[str, ...]  # verbatim vendor sentences (VENDOR provenance)
    credential_claims: tuple[str, ...]  # verbatim vendor phrases (VENDOR provenance)
    founded_years: tuple[int, ...]  # years the vendor claims
    pricing_language: tuple[str, ...]  # vendor-stated pricing phrases; NOT prices
    last_updated: date | None
    months_since_update: int | None
    rating: float
    rating_count: int
    verification_status: str = "not_available"

    @property
    def freshness(self) -> str:
        m = self.months_since_update
        if m is None:
            return "unknown"
        return "current" if m <= FRESH_MONTHS else "dated" if m <= STALE_MONTHS else "outdated"


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


def _snip(s: str, n: int = 220) -> str:
    return s if len(s) <= n else s[: n - 3].rstrip() + "..."


def _parse_date(s: str) -> date | None:
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s or "")
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None
    except ValueError:
        return None


def build_profile(x: Listing, today: date | None = None) -> VendorProfile:
    today = today or date.today()
    details = dict(x.service_details)
    corpus = " ".join([x.description, *details.values()])
    sents = _sentences(corpus)
    np_claims = tuple(dict.fromkeys(
        _snip(s.lstrip("•*- ")) for s in sents
        if NONPROFIT_RE.search(s) and len(s.split()) >= 4))[:3]
    creds = tuple(dict.fromkeys(m.group(0).strip() for m in CREDENTIAL_RE.finditer(corpus)))[:5]
    years = tuple(sorted({int(m.group(1)) for m in FOUNDED_RE.finditer(corpus)}))
    pricing = tuple(dict.fromkeys(m.group(0).lower() for m in PRICING_RE.finditer(corpus)))
    updated = _parse_date(x.modified)
    months = ((today.year - updated.year) * 12 + today.month - updated.month) if updated else None
    return VendorProfile(
        listing=x,
        services=tuple(ServiceEntry(c, details.get(c, "")) for c in x.categories),
        nonprofit_claims=np_claims, credential_claims=creds, founded_years=years,
        pricing_language=pricing, last_updated=updated, months_since_update=months,
        rating=x.rating, rating_count=x.rating_count,
    )


@dataclass(frozen=True)
class Credibility:
    level: str  # strong | moderate | limited | unverified | insufficient | concerns
    summary: str
    independent_evidence: tuple[str, ...]  # PLATFORM / REVIEWER provenance
    vendor_claims: tuple[str, ...]  # VENDOR provenance (unverified)
    gaps: tuple[str, ...]
    conflicts: tuple[str, ...]


LEVEL_TEXT = {
    "strong": "Strong independent evidence",
    "moderate": "Some independent evidence",
    "limited": "Limited independent evidence",
    "unverified": "No independent evidence (vendor-stated information only)",
    "insufficient": "Too little information to assess",
    "concerns": "Reviewers have raised concerns",
}


def bayesian_rating(rating: float, count: int, prior: float = 3.5, weight: int = 5) -> float:
    """Shrinks a rating toward a neutral prior so a single review cannot dominate."""
    return (rating * count + prior * weight) / (count + weight) if count >= 0 else prior


def assess_credibility(p: VendorProfile) -> Credibility:
    """Evidence-based and independent of paid status, which is never available to this code."""
    indep: list[str] = []
    claims: list[str] = []
    gaps: list[str] = []
    conflicts: list[str] = []

    if p.rating_count > 0:
        indep.append(f"{p.rating_count} review{'s' if p.rating_count != 1 else ''}, average "
                     f"{p.rating:.1f}/5 ({REVIEWER})")
        if p.rating <= 0:
            conflicts.append("Review count is above zero but the average rating is 0.")
    else:
        gaps.append("No reviews on AltruList yet.")
    if p.last_updated:
        indep.append(f"Listing last updated {p.last_updated:%Y-%m} ({PLATFORM})")
    if p.freshness == "outdated":
        gaps.append(f"Profile not updated for {p.months_since_update} months, so details may be "
                    "out of date.")
    elif p.freshness == "dated":
        gaps.append("Profile has not been updated in over a year.")
    if p.verification_status == "not_available":
        gaps.append("AltruList does not currently verify provider credentials.")

    claims.extend(f"Claims credential: {c}" for c in p.credential_claims)
    claims.extend(f"Says: \"{c}\"" for c in p.nonprofit_claims[:1])
    if p.founded_years:
        claims.append(f"Claims to have operated since {p.founded_years[0]}")
    if len(p.founded_years) > 1:
        conflicts.append("The profile text gives different start years: "
                         + ", ".join(map(str, p.founded_years)) + ".")
    if p.listing.categories and not any(e.detail for e in p.services) and not p.listing.description:
        gaps.append("Listed services have no supporting description.")
    if not p.listing.website:
        gaps.append("No website listed.")

    n, r = p.rating_count, p.rating
    substantive = len(p.listing.description) >= 300 or any(e.detail for e in p.services)
    if n >= MIN_REVIEWS_MODERATE and r < 3.0:
        level = "concerns"
    elif n >= MIN_REVIEWS_STRONG and r >= 4.3:
        level = "strong"
    elif n >= MIN_REVIEWS_MODERATE and r >= 3.5:
        level = "moderate"
    elif n > 0:
        level = "limited"
    elif substantive:
        level = "unverified"
    else:
        level = "insufficient"
    return Credibility(level, LEVEL_TEXT[level], tuple(indep), tuple(claims), tuple(gaps),
                       tuple(conflicts))
