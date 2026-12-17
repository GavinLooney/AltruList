"""Review analysis. Reviews are customer OPINIONS: weighted, labelled, never stated as facts.

Inputs are the current published review set only (edited reviews are replaced and removed
reviews are gone, so they cannot linger in recommendations). Having no reviews is neutral:
nothing here penalises a vendor for it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from altrulist.directory.models import Review

from .changes_util import months_between
from .text import detect_manipulation, safe_vendor_text

HALF_LIFE_MONTHS = 24.0
UNVERIFIED_WEIGHT = 0.7
PRIOR_MEAN, PRIOR_STRENGTH = 3.5, 3.0

STRENGTHS = {
    "communication": r"responsive|communicat|kept us (informed|updated)|timely|returned (our )?calls",
    "results": r"exceeded|raised|reached our goal|successful|results|delivered|hit our (goal|target)",
    "expertise": r"knowledgeable|expert|experienced|deep understanding|professional",
    "partnership": r"partner|collaborat|supportive|listened|understood our",
    "value": r"worth|great value|fair price|reasonable",
}
CONCERNS = {
    "missed deadlines": r"late|delay|missed (the )?deadline|behind schedule",
    "unresponsive": r"unresponsive|never (replied|responded|returned)|hard to reach|ghosted",
    "cost": r"over budget|overpriced|expensive|hidden fees|cost more than",
    "quality": r"poor quality|sloppy|disappointed|did(n't| not) deliver|not what we expected",
    "would not recommend": r"would not recommend|wouldn'?t recommend|do not hire|avoid",
}


@dataclass(frozen=True)
class ReviewQuote:
    text: str
    rating: float
    date: str
    verified: bool
    relevant: bool


@dataclass(frozen=True)
class ReviewInsights:
    count: int
    average: float  # plain mean
    weighted: float  # recency/verification weighted, shrunk toward a neutral prior
    verified_count: int
    recent_count: int  # within 12 months
    quotes: tuple[ReviewQuote, ...]
    strengths: tuple[tuple[str, int], ...]  # recurring themes only (>= 2 reviews)
    concerns: tuple[tuple[str, int], ...]
    flags: tuple[str, ...]  # suspicious patterns; shown, never silently acted on
    confidence: str  # none | low | moderate | high
    summary: str

    @property
    def usable(self) -> bool:
        return self.count > 0


def _norm(t: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", t.lower()).strip()


def _day(s: str) -> date | None:
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def analyze_reviews(reviews: list[Review] | tuple[Review, ...], *, topics: list[str] | None = None,
                    today: date | None = None) -> ReviewInsights:
    today = today or date.today()
    if not reviews:
        return ReviewInsights(0, 0.0, 0.0, 0, 0, (), (), (), (), "none",
                              "No reviews yet: independent reputation evidence is limited "
                              "(this says nothing against the provider).")
    flags: list[str] = []
    # duplicates (same text posted more than once) count once
    seen: dict[str, Review] = {}
    dups = 0
    for r in sorted(reviews, key=lambda r: r.id):
        key = _norm(r.text)
        if len(key) >= 20 and key in seen:
            dups += 1
            continue
        seen[key or f"#{r.id}"] = r
    uniq = list(seen.values())
    if dups:
        flags.append(f"{dups} review(s) repeat the same wording and were counted once")
    days = sorted(d for r in uniq if (d := _day(r.created or r.modified)))
    if len(uniq) >= 5:
        for i in range(len(days) - 4):
            if (days[i + 4] - days[i]).days <= 2:
                flags.append("5 or more reviews were posted within two days")
                break
    short = sum(1 for r in uniq if len(r.text.split()) < 4)
    if len(uniq) >= 5 and all(r.rating >= 5 for r in uniq) and short / len(uniq) >= 0.6:
        flags.append("all ratings are 5 stars and most reviews have almost no text")

    w_sum = w_tot = 0.0
    recent = verified = 0
    for r in uniq:
        d = _day(r.modified or r.created)
        age = months_between(d, today) if d else 24
        w = 0.5 ** (max(age, 0) / HALF_LIFE_MONTHS) * (1.0 if r.verified else UNVERIFIED_WEIGHT)
        w_sum += w * r.rating
        w_tot += w
        recent += age <= 12
        verified += r.verified
    weighted = (w_sum + PRIOR_MEAN * PRIOR_STRENGTH) / (w_tot + PRIOR_STRENGTH)
    avg = sum(r.rating for r in uniq) / len(uniq)

    def themes(book: dict[str, str]) -> tuple[tuple[str, int], ...]:
        out = []
        for name, rx in book.items():
            n = sum(1 for r in uniq if re.search(rx, r.text, re.IGNORECASE))
            if n >= 2:
                out.append((name, n))
        return tuple(sorted(out, key=lambda t: -t[1]))

    topic_rx = [re.compile(t, re.IGNORECASE) for t in (topics or []) if t]
    quotes: list[tuple[float, ReviewQuote]] = []
    for r in uniq:
        if not r.text.strip() or detect_manipulation(r.text):
            continue  # instruction-like review text is never quoted
        rel = any(rx.search(r.text) for rx in topic_rx)
        d = _day(r.modified or r.created)
        recency = 0.5 ** (max(months_between(d, today) if d else 24, 0) / HALF_LIFE_MONTHS)
        score = (2.0 if rel else 0.0) + recency + (0.3 if r.verified else 0.0)
        txt = safe_vendor_text(r.text)[:240].rstrip(".")
        if txt:
            quotes.append((score, ReviewQuote(txt, r.rating, (r.modified or r.created)[:10],
                                              r.verified, rel)))
    quotes.sort(key=lambda t: -t[0])
    n = len(uniq)
    conf = "low" if n < 3 else "moderate" if n < 10 else "high"
    if flags and conf == "high":
        conf = "moderate"
    summary = (f"{n} published review(s), average {avg:.1f}/5"
               + (f"; {verified} marked as verified customers" if verified else
                  "; none marked as verified customers")
               + (f"; {recent} from the last 12 months" if recent != n else ""))
    return ReviewInsights(n, round(avg, 2), round(weighted, 2), verified, recent,
                          tuple(q for _, q in quotes[:2]), themes(STRENGTHS), themes(CONCERNS),
                          tuple(dict.fromkeys(flags)), conf, summary)
