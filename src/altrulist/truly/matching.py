"""Explainable, configurable vendor matching.

Candidates come from DirectoryIndex.search (service relevance); this module adds separate,
named factors, each with a plain-language explanation and a provenance label:

  service_relevance     does the vendor list / describe the service the user needs?
  nonprofit_experience  does the vendor's own text mention nonprofit work? (vendor claim)
  reputation            reviewer ratings, shrunk toward a neutral prior (only if reviews exist)
  geography             in the requested place / nationwide / elsewhere
  budget                vendor-stated pricing language vs a stated budget (pricing is NOT published)
  needs_fit             overlap with stated cause, organisation type and preferences

A factor with no data is EXCLUDED and the remaining weights are renormalised, so missing
information neither rewards nor penalises a vendor (it is reported as a limitation instead).
Credibility is assessed separately (profile.py) and never feeds the score; paid status is not
available to this code at all.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from datetime import date
from typing import Any

from altrulist.directory import DirectoryIndex, Listing, Match
from altrulist.directory.search import tokenize

from .knowledge import knowledge_fit
from .needs import Needs
from .profile import (
    PLATFORM,
    REVIEWER,
    VENDOR,
    Credibility,
    VendorProfile,
    assess_credibility,
    bayesian_rating,
    build_profile,
)
from .taxonomy import FAMILIES, specialty_hits
from .text import safe_vendor_text

CANDIDATES = 15
MIN_TEXT_ONLY = 0.6  # relative relevance needed by a vendor that lacks the exact category
MIN_RELEVANCE = 0.3


@dataclass(frozen=True)
class MatchWeights:
    service_relevance: float = 0.45
    nonprofit_experience: float = 0.12
    reputation: float = 0.15
    geography: float = 0.15
    budget: float = 0.05
    needs_fit: float = 0.08

    def __post_init__(self) -> None:
        vals = [getattr(self, f.name) for f in fields(self)]
        if any(v < 0 for v in vals) or sum(vals) <= 0:
            raise ValueError("Match weights must be non-negative and not all zero")

    @classmethod
    def from_dict(cls, d: dict[str, float]) -> MatchWeights:
        unknown = set(d) - {f.name for f in fields(cls)}
        if unknown:
            raise ValueError(f"Unknown weight(s): {sorted(unknown)}")
        return cls(**d)


@dataclass(frozen=True)
class FactorScore:
    name: str
    value: float | None  # 0..1, or None when there is no data (factor excluded)
    weight: float
    explanation: str
    provenance: str


@dataclass(frozen=True)
class Recommendation:
    listing: Listing
    profile: VendorProfile
    credibility: Credibility
    score: float  # 0..1
    factors: tuple[FactorScore, ...]
    reasons: tuple[str, ...]  # user-facing "why it fits" lines, each ends with its provenance
    limitations: tuple[str, ...]
    location_match: str | None
    matched_services: tuple[str, ...]
    relevance: float = 1.0  # service relevance relative to the best candidate (0..1)
    # How the provider qualified: core (directly delivers the service family), related (adjacent
    # service), category (lists the requested category), text (profile text only).
    qualification: str = "category"
    specialty_hits: tuple[str, ...] = ()

    @property
    def fit_label(self) -> str:
        score = self.score if self.qualification in {"core", "category"} else min(self.score, 0.74)
        if self.qualification == "related":
            score = min(score, 0.6)  # an adjacent service is never a strong fit
        return "Strong fit" if score >= 0.75 else "Good fit" if score >= 0.5 else "Partial fit"


@dataclass(frozen=True)
class RankResult:
    status: str  # ok | no_match | empty_category | empty_query
    recommendations: tuple[Recommendation, ...] = ()
    message: str = ""
    empty_categories: tuple[str, ...] = ()
    requested_locations: tuple[str, ...] = ()


def _quote(s: str) -> str:
    return f"“{s}”"


def _specialty_quote(fam, label: str, corpus: str) -> str:
    import re
    rx = fam.specialties.get(label)
    if not rx:
        return ""
    for sent in re.split(r"(?<=[.!?])\s+", safe_vendor_text(corpus)):
        if re.search(rx, sent, re.IGNORECASE):
            return sent.strip()[:220].rstrip(".")
    return ""


def intent_matches(index: DirectoryIndex, needs: Needs) -> list[Match]:
    """Providers that QUALIFY for the customer's service family (list a core or related category).
    Providers listing none of them are excluded outright, whatever else their text mentions."""
    fam = FAMILIES[needs.intent]  # type: ignore[index]
    out: list[Match] = []
    for d in index._docs:
        cats = set(d.listing.categories)
        core, related = cats & set(fam.core), cats & set(fam.related)
        if not (core or related):
            continue
        loc = index._location_match(d, needs.locations) if needs.locations else None
        out.append(Match(d.listing, 1.0 if core else 0.5, (), tuple(sorted(core | related)), loc))
    return out


def rank_intent(index: DirectoryIndex, needs: Needs, w: MatchWeights, limit: int,
                today: date | None, kb: Any = None) -> RankResult:
    fam = FAMILIES[needs.intent]  # type: ignore[index]
    cands = intent_matches(index, needs)
    if not cands:
        return RankResult("no_match", message=f"No listed providers offer {fam.label} yet.",
                          requested_locations=tuple(needs.locations))
    recs = [score_candidate(m, 1.0, needs, w, today, kb) for m in cands]
    core = [r for r in recs if r.qualification == "core"]
    # adjacent services only fill in when direct providers are scarce, or show real specialty
    related = [r for r in recs if r.qualification == "related" and (r.specialty_hits or len(core) < 2)]
    out = core + (related if len(core) < limit else [r for r in related if r.specialty_hits])
    out.sort(key=lambda r: (-r.score, r.listing.name.lower(), r.listing.id))
    return RankResult("ok", tuple(out[:limit]), requested_locations=tuple(needs.locations))


def _overlap_terms(needs_terms: list[str], p: VendorProfile) -> list[str]:
    corpus = set(tokenize(" ".join([p.listing.description, *(e.detail for e in p.services)])))
    return [t for t in needs_terms if set(tokenize(t)) and set(tokenize(t)) <= corpus]


def _topic_patterns(needs: Needs) -> list[str]:
    """Regexes describing the requested work; used to pick the MOST RELEVANT reviews."""
    import re
    pats = [re.escape(s.lower()) for s in needs.services]
    fam = FAMILIES.get(needs.intent or "")
    if fam:
        for sp in [*needs.specialties, *needs.inferred_specialties]:
            if sp in fam.specialties:
                pats.append(fam.specialties[sp])
        pats += [re.escape(c.lower()) for c in fam.core]
        if fam.key == "fundraising":
            pats += [r"fundrais", r"campaign", r"major gift"]
    return pats


def score_candidate(m: Match, top_score: float, needs: Needs, w: MatchWeights,
                    today: date | None = None, kb: Any = None) -> Recommendation:
    x = m.listing
    p = build_profile(x, today)
    cred = assess_credibility(p)
    factors: list[FactorScore] = []
    reasons: list[str] = []
    limits: list[str] = []

    # --- service relevance (qualification happens before scoring, see rank) --------------
    rel = min(1.0, m.score / top_score) if top_score > 0 else 0.0
    qualification = "category"
    hits: tuple[str, ...] = ()
    if needs.intent in FAMILIES:
        fam = FAMILIES[needs.intent]
        wanted = [c for c in m.matched_categories if c in fam.core or c in fam.related]
        core = [c for c in wanted if c in fam.core]
        qualification = "core" if core else "related"
        corpus = " ".join([x.description, *(e.detail for e in p.services)])
        hits = tuple(specialty_hits(fam, [*needs.specialties, *needs.inferred_specialties], corpus))
        asked = len(needs.specialties) + 0.5 * len(needs.inferred_specialties)
        got = len([h for h in hits if h in needs.specialties]) + 0.5 * len(
            [h for h in hits if h in needs.inferred_specialties])
        base = 0.65 if core else 0.35
        value = base + (0.35 * got / asked if asked else 0.0 if not core else 0.15)
        value = min(1.0, value)
        expl = f"Lists {', '.join(wanted)}"
        shown = core or wanted
        reasons.append(f"Lists {', '.join(shown[:3])}{' and others' if len(shown) > 3 else ''}, "
                       f"which {'directly fit' if core else 'partly fit'} {fam.label}")
        if hits:
            quote = _specialty_quote(fam, hits[0], corpus)
            tag = "stated" if hits[0] in needs.specialties else "relevant to your goal"
            reasons.append(f"Mentions {', '.join(hits)} ({tag})"
                           + (f": {_quote(quote)}" if quote else ""))
        elif needs.specialties:
            limits.append("Its profile doesn't mention " + ", ".join(needs.specialties)
                          + "; ask whether it has that experience.")
        if not core:
            limits.append(f"Offers an adjacent service rather than {fam.label} itself.")
    else:
        wanted = [s for s in needs.services if s in x.categories]
        if needs.services:
            value = 0.6 * rel + 0.4 * (1.0 if wanted else 0.0)
        else:
            value = rel
            qualification = "text"
        if wanted:
            expl = f"Lists {', '.join(wanted)}"
            reasons.append(f"Lists {', '.join(wanted)} as a service")
            detail = next((e.detail for e in p.services if e.category in wanted and e.detail), "")
            if detail:
                sent = next(iter(s for s in safe_vendor_text(detail).split(". ") if s), "")
                reasons.append(f"Describes its {wanted[0]} work: {_quote(sent[:200].rstrip('.'))}")
        elif m.matched_terms:
            qualification = "text"
            expl = f"Profile text matches: {', '.join(m.matched_terms[:4])}"
            reasons.append(f"Its profile mentions {', '.join(m.matched_terms[:4])}")
        else:
            qualification = "text"
            expl = "Related to your request"
        if needs.services and not wanted:
            limits.append("Does not list your requested service as a category; the match is "
                          "based on its profile text.")
    factors.append(FactorScore("service_relevance", value, w.service_relevance, expl, VENDOR))

    # --- nonprofit experience ----------------------------------------------------------
    n_claims = len(p.nonprofit_claims)
    if n_claims:
        v = 1.0 if n_claims >= 2 else 0.6
        factors.append(FactorScore("nonprofit_experience", v, w.nonprofit_experience,
                                   "Profile text mentions nonprofit work", VENDOR))
        reasons.append(f"Says: {_quote(p.nonprofit_claims[0])}")
    else:
        factors.append(FactorScore("nonprofit_experience", 0.0, w.nonprofit_experience,
                                   "No nonprofit experience stated in the profile", VENDOR))
        limits.append("Its profile does not mention nonprofit experience (that does not mean it "
                      "has none).")

    # --- reputation (published reviews only; opinions, never facts) ----------------------
    ins = kb.insights(x.id, _topic_patterns(needs), today) if kb is not None else None
    if ins is not None and ins.usable:
        factors.append(FactorScore("reputation", ins.weighted / 5.0, w.reputation,
                                   ins.summary, REVIEWER))
        reasons.append(f"Rated {ins.average:.1f}/5 from {ins.count} published review(s) "
                       "[reviewer opinions; not verified by AltruList]")
        rquote = next((q for q in ins.quotes if q.relevant), None)
        if rquote:
            reasons.append(f"A reviewer wrote about similar work: {_quote(rquote.text)} "
                           f"[{'verified customer' if rquote.verified else 'reviewer opinion, unverified'}]")
        if ins.strengths:
            reasons.append("Reviewers repeatedly mention: "
                           + ", ".join(t for t, _ in ins.strengths[:3]) + " [reviewer opinions]")
        if ins.concerns:
            limits.append("Several reviewers raise concerns about: "
                          + ", ".join(t for t, _ in ins.concerns[:3]) + " [reviewer opinions]")
        for fl in ins.flags:
            limits.append(f"Review patterns need checking: {fl}.")
        if ins.confidence == "low":
            limits.append(f"Only {ins.count} review(s) so far, so treat the rating as a weak signal.")
    elif p.rating_count > 0:
        v = bayesian_rating(p.rating, p.rating_count) / 5.0
        factors.append(FactorScore("reputation", v, w.reputation,
                                   f"{p.rating_count} review(s), average {p.rating:.1f}/5",
                                   REVIEWER))
        reasons.append(f"Rated {p.rating:.1f}/5 from {p.rating_count} review(s) [{REVIEWER}]")
    else:
        factors.append(FactorScore("reputation", None, w.reputation,
                                   "No reviews yet; not used in ranking", PLATFORM))
        limits.append("No reviews on AltruList yet, so independent reputation evidence is "
                      "limited (this is not a mark against the provider).")

    # --- geography ---------------------------------------------------------------------
    if needs.locations:
        asked = ", ".join(q.title() for q in needs.locations)
        if m.location_match == "local":
            factors.append(FactorScore("geography", 1.0, w.geography,
                                       f"Based in or serving {asked}", VENDOR))
            reasons.append(f"Based in or serving {asked}")
        elif m.location_match == "state":
            factors.append(FactorScore("geography", 0.6, w.geography,
                                       "Based in the same state, region not confirmed", VENDOR))
            reasons.append(f"Based in the same state as {asked}; ask whether it covers that area")
        elif m.location_match == "nationwide":
            factors.append(FactorScore("geography", 0.7, w.geography,
                                       "States it serves clients nationwide", VENDOR))
            reasons.append(f"States it serves clients nationwide, including {asked}")
        else:
            factors.append(FactorScore("geography", 0.2, w.geography,
                                       f"Not listed as serving {asked}", VENDOR))
            limits.append(f"Not listed as serving {asked}; it may still work remotely, so ask.")
    else:
        factors.append(FactorScore("geography", None, w.geography, "No place requested", VENDOR))

    # --- budget ------------------------------------------------------------------------
    if needs.budget:
        limits.append("Pricing is not published in the directory, so I can't tell whether it "
                      "fits your budget; ask for a quote.")
        if needs.budget.kind in {"limited", "pro_bono"} and p.pricing_language:
            factors.append(FactorScore("budget", 1.0, w.budget,
                                       "Uses pricing language: " + ", ".join(p.pricing_language),
                                       VENDOR))
            reasons.append("Mentions " + ", ".join(p.pricing_language[:2])
                           + " in its profile (not a verified price)")
        else:
            factors.append(FactorScore("budget", None, w.budget,
                                       "No published pricing; cannot assess", VENDOR))
    else:
        factors.append(FactorScore("budget", None, w.budget, "No budget stated", VENDOR))

    # --- needs fit (stated focus + organisation size + campaign scale) ------------------
    want_terms = list(needs.cause_terms)
    if needs.org_type:
        want_terms.append(needs.org_type)
    if "small_firm" in needs.preferences:
        want_terms += ["boutique", "independent"]
    if "remote_ok" in needs.preferences:
        want_terms += ["remote", "virtual"]
    parts: list[float] = []
    fit_expl: list[str] = []
    if want_terms:
        hit = _overlap_terms(want_terms, p)
        v = len(hit) / len(want_terms)
        if "remote_ok" in needs.preferences and x.service_area:
            from altrulist.directory.search import _NATIONWIDE
            if any(t in x.service_area.lower() for t in _NATIONWIDE):
                v = max(v, 0.5)
        parts.append(v)
        fit_expl.append(("Profile mentions " + ", ".join(hit)) if hit
                        else "Profile does not mention your stated focus")
        if hit:
            reasons.append(f"Profile mentions {', '.join(hit)}, which you said matters")
    if kb is not None:
        kv, kreasons, klimits = knowledge_fit(kb, x.id, needs)
        if kv is not None:
            parts.append(kv)
            fit_expl.extend(kreasons + klimits)
            reasons.extend(f"{r} [vendor-stated]" for r in kreasons)
            limits.extend(klimits)
    if parts:
        factors.append(FactorScore("needs_fit", sum(parts) / len(parts), w.needs_fit,
                                   "; ".join(fit_expl), VENDOR))
    else:
        factors.append(FactorScore("needs_fit", None, w.needs_fit, "No extra preferences", VENDOR))

    used = [f for f in factors if f.value is not None and f.weight > 0]
    total_w = sum(f.weight for f in used)
    score = sum(f.weight * f.value for f in used) / total_w if total_w else 0.0  # type: ignore[operator]
    limits.extend(g for g in cred.gaps if g not in limits and "reviews" not in g.lower())
    limits.extend(f"Conflicting information: {c}" for c in cred.conflicts)
    return Recommendation(x, p, cred, round(score, 3), tuple(factors), tuple(reasons),
                          tuple(dict.fromkeys(limits)), m.location_match, tuple(wanted),
                          round(rel, 3), qualification, hits)


def rank(index: DirectoryIndex, needs: Needs, weights: MatchWeights | None = None,
         limit: int = 5, today: date | None = None, kb: Any = None) -> RankResult:
    w = weights or MatchWeights()
    if needs.intent in FAMILIES and not needs.services:
        return rank_intent(index, needs, w, limit, today, kb)
    empties = tuple(c for c in needs.services if index.category_counts.get(c, 0) == 0)
    if needs.services and len(empties) == len(needs.services):
        # the user asked for categories that have no providers: say so instead of padding the
        # answer with loosely related vendors
        return RankResult("empty_category", empty_categories=empties,
                          message="No providers are listed in: " + ", ".join(empties) + ".",
                          requested_locations=tuple(needs.locations))
    res = index.search(needs.search_text(), limit=CANDIDATES)
    if res.status != "ok":
        return RankResult(res.status, message=res.message, empty_categories=res.empty_categories,
                          requested_locations=res.requested_locations)
    top = max(m.score for m in res.matches)
    recs = [score_candidate(m, top, needs, w, today, kb) for m in res.matches]
    # precision floor: when providers list the requested service, only text-only matches that are
    # nearly as relevant may follow them; weak tails are dropped instead of padded in
    exact = [r for r in recs if r.matched_services]
    if needs.services and exact:
        recs = exact + [r for r in recs if not r.matched_services and r.relevance >= MIN_TEXT_ONLY]
    else:
        recs = [r for r in recs if r.relevance >= MIN_RELEVANCE]
    recs.sort(key=lambda r: (-r.score, r.listing.name.lower(), r.listing.id))
    return RankResult("ok", tuple(recs[:limit]), requested_locations=res.requested_locations)
