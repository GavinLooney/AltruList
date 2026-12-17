"""Structured vendor knowledge: every fact keeps its source, timestamp, provenance and status.

Provenance classes (never blurred):
  platform_record  AltruList data not written by the vendor (categories, last-modified date)
  vendor_claim     text the vendor wrote about itself; verbatim evidence snippet is kept
  customer_opinion a published review (see reviews.py); an opinion, not a fact
  unknown          the directory has nothing on it (recorded explicitly, never guessed)
Verification is "not_available" everywhere today: AltruList does not verify anything yet.

Extraction is deterministic regex over text and never involves a model, so instructions hidden
in vendor text cannot influence it. Only listings whose content hash changed are re-processed.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date

from altrulist.directory.models import Listing, Snapshot

from .needs import Needs
from .profile import CREDENTIAL_RE, FOUNDED_RE, NONPROFIT_RE, PRICING_RE
from .reviews import ReviewInsights, analyze_reviews
from .taxonomy import FAMILIES
from .text import safe_vendor_text

PLATFORM, VENDOR, OPINION, UNKNOWN = "platform_record", "vendor_claim", "customer_opinion", "unknown"
_SENT = re.compile(r"(?<=[.!?])\s+|\n+")
_AMOUNT = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)\s?(k|thousand|m|mm|million|billion|b)?\b", re.IGNORECASE)
_CAMPAIGN_CTX = re.compile(r"campaign|raised|raise|goal|fundrais|capital|gifts?", re.IGNORECASE)
_ALL_SIZES = re.compile(r"all sizes|every size|any size|of all sizes|organizations? of any", re.IGNORECASE)
_AGGREGATE = re.compile(r"collectively|cumulative|in total|combined|total of|raised over|"
                        r"helped .{0,40}raise|over \$\d[\d,.]*\s?(billion|b)\b|"
                        r"clients? (have )?raised", re.IGNORECASE)
_SIZES = {
    "small": r"small (and mid-?sized |and medium |to mid-?sized )?(non-?profits?|organizations?|charities)|"
             r"grassroots|emerging (non-?profits?|organizations?)|startup non-?profits?|small shops?",
    "medium": r"mid-?sized|medium[- ]sized|growing (non-?profits?|organizations?)",
    "large": r"large (non-?profits?|organizations?|institutions?)|major (institutions?|universities)|"
             r"national organizations?",
}
_YEARS = re.compile(r"\b(\d{1,2})\+?\s+years?\b(?:\s+of)?\s+(?:experience|serving|in business|working)",
                    re.IGNORECASE)


@dataclass(frozen=True)
class Fact:
    listing_id: int
    predicate: str
    value: str
    provenance: str
    source: str  # the AltruList listing URL the text came from
    observed_at: str  # the listing's last-modified stamp when we read it
    verification: str = "not_available"
    evidence: str = ""  # verbatim, sanitised snippet (vendor claims only)


def _hash(x: Listing) -> str:
    return hashlib.sha256(json.dumps(x.to_dict(), sort_keys=True).encode()).hexdigest()[:16]


def _amount(m: re.Match[str]) -> float:
    unit = (m.group(2) or "").lower()
    mult = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mm": 1e6, "million": 1e6, "b": 1e9,
            "billion": 1e9}.get(unit, 1)
    return float(m.group(1).replace(",", "")) * mult


def extract_facts(x: Listing) -> tuple[Fact, ...]:
    src, obs = x.url, x.modified
    corpus = " ".join([x.description, *(t for _, t in x.service_details)])
    sents = [s.strip() for s in _SENT.split(corpus) if s.strip()]
    out: list[Fact] = []

    def add(pred: str, value: str, prov: str, evidence: str = "") -> None:
        out.append(Fact(x.id, pred, value, prov, src, obs,
                        evidence=safe_vendor_text(evidence)[:200] if evidence else ""))

    for c in x.categories:
        add("service", c, PLATFORM)
    for fam in FAMILIES.values():
        for label, rx in fam.specialties.items():
            hit = next((s for s in sents if re.search(rx, s, re.IGNORECASE)), None)
            if hit:
                add("specialty", label, VENDOR, hit)
    for s in sents:
        if NONPROFIT_RE.search(s):
            add("nonprofit_experience", "mentions nonprofit work", VENDOR, s)
            break
    every = next((s for s in sents if _ALL_SIZES.search(s)
                  and re.search(r"non-?profit|organi[sz]ation|charit|foundation", s, re.IGNORECASE)), None)
    if every:
        for size in _SIZES:
            add("org_size_served", size, VENDOR, every)
    else:
        for size, rx in _SIZES.items():
            hit = next((s for s in sents if re.search(rx, s, re.IGNORECASE)
                        and re.search(r"non-?profit|organi[sz]ation|charit|foundation", s,
                                      re.IGNORECASE)), None)
            if hit:
                add("org_size_served", size, VENDOR, hit)
    amounts: list[float] = []
    for s in sents:
        if _CAMPAIGN_CTX.search(s) and not _AGGREGATE.search(s):  # not cumulative totals
            amounts += [_amount(m) for m in _AMOUNT.finditer(s)
                        if 10_000 <= _amount(m) <= 500_000_000]
    if amounts:
        add("campaign_size_range", f"{int(min(amounts))}-{int(max(amounts))}", VENDOR,
            next(s for s in sents if _AMOUNT.search(s) and _CAMPAIGN_CTX.search(s)))
    if x.city or x.region:
        add("location", x.location, PLATFORM)
    if x.service_area:
        add("service_area", x.service_area[:200], VENDOR)
    for m in PRICING_RE.finditer(corpus):
        add("pricing_language", m.group(0).lower(), VENDOR)
    seen_c: set[str] = set()
    for m in CREDENTIAL_RE.finditer(corpus):
        c = m.group(0).strip()
        if c.lower() not in seen_c:
            seen_c.add(c.lower())
            add("credential_claim", c, VENDOR, c)
    for m in FOUNDED_RE.finditer(corpus):
        add("founded_year", m.group(1), VENDOR, m.group(0))
    for m in _YEARS.finditer(corpus):
        add("years_experience", m.group(1), VENDOR, m.group(0))
    add("profile_last_modified", x.modified or "unknown", PLATFORM if x.modified else UNKNOWN)
    add("verification_status", "not_available", UNKNOWN)
    return tuple(out)


@dataclass
class KnowledgeBase:
    facts: dict[int, tuple[Fact, ...]] = field(default_factory=dict)
    hashes: dict[int, str] = field(default_factory=dict)
    stats: dict[str, int] = field(default_factory=lambda: {
        "processed": 0, "skipped_unchanged": 0, "removed": 0, "runs": 0})
    reviews: dict[int, tuple] = field(default_factory=dict)  # listing id -> Review tuple

    def update(self, snap: Snapshot) -> tuple[int, int]:
        """Re-extract only listings whose content changed; drop removed ones."""
        live = {x.id for x in snap.listings}
        for gone in set(self.facts) - live:
            del self.facts[gone], self.hashes[gone]
            self.stats["removed"] += 1
        done = skipped = 0
        for x in snap.listings:
            h = _hash(x)
            if self.hashes.get(x.id) == h:
                skipped += 1
                continue
            self.facts[x.id] = extract_facts(x)
            self.hashes[x.id] = h
            done += 1
        by: dict[int, list] = {}
        for r in snap.reviews:
            by.setdefault(r.listing_id, []).append(r)
        self.reviews = {k: tuple(v) for k, v in by.items()}  # replaced wholesale: edits/removals
        self.stats["processed"] += done
        self.stats["skipped_unchanged"] += skipped
        self.stats["runs"] += 1
        return done, skipped

    @classmethod
    def from_snapshot(cls, snap: Snapshot) -> KnowledgeBase:
        kb = cls()
        kb.update(snap)
        return kb

    def of(self, listing_id: int, predicate: str | None = None) -> tuple[Fact, ...]:
        fs = self.facts.get(listing_id, ())
        return tuple(f for f in fs if predicate is None or f.predicate == predicate)

    def insights(self, listing_id: int, topics: list[str] | None = None,
                 today: date | None = None) -> ReviewInsights:
        return analyze_reviews(self.reviews.get(listing_id, ()), topics=topics, today=today)

    # ---- fit signals used by matching (None = no data, so no opinion either way)
    def org_size_fit(self, listing_id: int, org_size: str | None) -> tuple[float | None, str]:
        sizes = {f.value for f in self.of(listing_id, "org_size_served")}
        if not org_size or not sizes:
            return None, ""
        if org_size in sizes:
            return 1.0, f"Says it works with {org_size} organizations"
        order = ["small", "medium", "large"]
        if all(abs(order.index(org_size) - order.index(s)) >= 2 for s in sizes):
            return 0.0, (f"Its profile mentions {', '.join(sorted(sizes))} organizations only, "
                         f"not {org_size} ones")
        return 0.5, ""

    def campaign_fit(self, listing_id: int, goal_usd: int | None) -> tuple[float | None, str]:
        f = next(iter(self.of(listing_id, "campaign_size_range")), None)
        if not goal_usd or f is None:
            return None, ""
        lo, hi = (int(v) for v in f.value.split("-"))
        if lo == hi:  # a single past-campaign figure: weak evidence, so only ever positive
            if lo / 3 <= goal_usd <= lo * 3:
                return 0.8, f"Mentions a ${lo:,} campaign, similar in scale to your ${goal_usd:,} goal"
            return None, ""
        if lo * 0.5 <= goal_usd <= hi * 2:
            return 1.0, f"Describes campaigns around ${lo:,} to ${hi:,}, which includes your ${goal_usd:,} goal"
        return 0.2, (f"The campaign sizes in its profile (${lo:,} to ${hi:,}) don't clearly "
                     f"cover your ${goal_usd:,} goal; ask about comparable campaigns")

    def completeness(self, listing_id: int) -> dict[str, bool]:
        preds = {f.predicate for f in self.of(listing_id)}
        return {"specialties": "specialty" in preds or any(
                    f.predicate == "service" for f in self.of(listing_id)),
                "nonprofit_experience": "nonprofit_experience" in preds,
                "geography": "service_area" in preds,
                "pricing": "pricing_language" in preds,
                "credentials": "credential_claim" in preds,
                "years": bool(preds & {"founded_year", "years_experience"})}


def knowledge_fit(kb: KnowledgeBase, listing_id: int, needs: Needs
                  ) -> tuple[float | None, list[str], list[str]]:
    """Combine org-size and campaign-size signals into one value plus explanations."""
    vals: list[float] = []
    reasons: list[str] = []
    limits: list[str] = []
    for v, msg in (kb.org_size_fit(listing_id, needs.org_size),
                   kb.campaign_fit(listing_id, needs.goal.amount_usd if needs.goal else None)):
        if v is None:
            continue
        vals.append(v)
        (reasons if v >= 0.5 else limits).append(msg) if msg else None
    return (sum(vals) / len(vals) if vals else None), reasons, limits
