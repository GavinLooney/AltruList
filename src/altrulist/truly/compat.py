"""Personalized compatibility assessment: how one provider lines up with THIS customer's needs.

Each criterion is classified by evidence, never guessed:
  confirmed     supported by directory data or a cited source that is not just the company's own claim
  potential     the company says so (listing text or its own website) but nothing independent confirms it
  incompatible  evidence points the other way
  unknown       nothing found (never a penalty, never assumed)
Numbers are OFF by default. If enabled (CompatConfig.show_score) the score is the weighted share of the
*known* criteria that are confirmed (1.0) or potential (0.5), reported together with how many criteria
could be judged at all, so it never implies precision the evidence doesn't have.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from ..research.models import (
    CUSTOMER_OPINION,
    INDEPENDENT,
    V_CORROBORATED,
    V_HUMAN,
    ResearchFact,
)
from .matching import Recommendation
from .needs import Needs
from .profile import Credibility

CONFIRMED, POTENTIAL, INCOMPATIBLE, UNKNOWN = "confirmed", "potential", "incompatible", "unknown"
ICON = {CONFIRMED: "✔ Confirmed", POTENTIAL: "◐ Potential", INCOMPATIBLE: "✖ Mismatch", UNKNOWN: "? Unknown"}

CRITERIA = ("services", "experience", "specialization", "objectives", "size", "geography", "budget",
            "timeline", "qualifications", "reviews", "verification")
LABELS = {"services": "Required services", "experience": "Nonprofit experience",
          "specialization": "Relevant specialization", "objectives": "Project objectives",
          "size": "Organization size", "geography": "Geography", "budget": "Budget",
          "timeline": "Timeline", "qualifications": "Professional qualifications",
          "reviews": "Customer reviews", "verification": "Verification status"}


@dataclass(frozen=True)
class CompatConfig:
    show_score: bool = False
    weights: tuple[tuple[str, float], ...] = tuple((k, 1.0) for k in CRITERIA)

    def weight(self, key: str) -> float:
        return dict(self.weights).get(key, 1.0)


@dataclass(frozen=True)
class Criterion:
    key: str
    status: str
    detail: str
    source: str  # where the evidence comes from (shown to the customer)

    @property
    def label(self) -> str:
        return LABELS[self.key]


@dataclass(frozen=True)
class Compatibility:
    listing_id: int
    name: str
    criteria: tuple[Criterion, ...]
    config: CompatConfig = field(default_factory=CompatConfig)

    def count(self, status: str) -> int:
        return sum(1 for c in self.criteria if c.status == status)

    def get(self, key: str) -> Criterion | None:
        return next((c for c in self.criteria if c.key == key), None)

    @property
    def score(self) -> tuple[float, int] | None:
        known = [c for c in self.criteria if c.status != UNKNOWN]
        if not known:
            return None
        w = sum(self.config.weight(c.key) for c in known)
        got = sum(self.config.weight(c.key) * {CONFIRMED: 1.0, POTENTIAL: 0.5}.get(c.status, 0.0)
                  for c in known)
        return round(got / w, 2), len(known)

    @property
    def summary(self) -> str:
        s = (f"{self.count(CONFIRMED)} confirmed, {self.count(POTENTIAL)} potential, "
             f"{self.count(INCOMPATIBLE)} mismatch, {self.count(UNKNOWN)} unknown")
        if self.config.show_score and self.score:
            v, n = self.score
            s += f" (evidence-weighted coverage {v:.0%} of the {n} criteria that could be judged)"
        return s

    @property
    def overall(self) -> tuple[str, str]:
        """(level, plain-language label). Unknown information is never scored as a weakness."""
        svc = self.get("services")
        if self.count(INCOMPATIBLE):
            return "mismatch", "Possible mismatch"
        if svc and svc.status == CONFIRMED and self.count(CONFIRMED) >= 3:
            return "good", "Good match on what can be checked"
        if svc and svc.status in (CONFIRMED, POTENTIAL):
            return "partial", "Relevant, with open questions"
        return "unclear", "Not enough information yet"

    def payload(self, badge_label: str = "") -> dict[str, object]:
        """Structured view for the chat UI: grouped criteria with their sources."""
        def grp(status: str) -> list[dict[str, str]]:
            return [{"label": c.label, "detail": c.detail, "source": c.source}
                    for c in self.criteria if c.status == status]
        level, label = self.overall
        ver = self.get("verification")
        return {"name": self.name, "level": level, "label": label, "summary": self.summary,
                "confirmed": grp(CONFIRMED), "potential": grp(POTENTIAL),
                "incompatible": grp(INCOMPATIBLE), "unknown": grp(UNKNOWN),
                "verification": badge_label or (ver.detail if ver else ""),
                "note": "Unknown means nothing was found yet. It is not a negative. 'Potential' means the "
                        "company says so but nothing independent confirms it."}

    @property
    def verdict(self) -> str:
        svc = self.get("services")
        if self.count(INCOMPATIBLE):
            bad = ", ".join(c.label.lower() for c in self.criteria if c.status == INCOMPATIBLE)
            return f"Possible mismatch on {bad}."
        if svc and svc.status == CONFIRMED and self.count(UNKNOWN) <= 6:
            return "Compatible on the points that can be checked; the unknowns below need answers from the company."
        if svc and svc.status == CONFIRMED:
            return "The service matches, but most other points are still unknown."
        return "Not enough evidence yet to call this a good match."


_MONEY = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)\s?(million|m\b|k\b|thousand)?", re.IGNORECASE)
_SIZE_WORDS = {"small": r"small(?:er)?\b.{0,25}(?:nonprofit|organi[sz]ation|charit|group)|grassroots|"
                        r"emerging|community-based|all sizes|any size",
               "medium": r"mid-?size|medium|all sizes|any size|growing",
               "large": r"large\b.{0,25}(?:nonprofit|organi[sz]ation|institution)|national|university|"
                        r"hospital|all sizes|any size"}


def amounts(text: str) -> list[int]:
    out = []
    for m in _MONEY.finditer(text):
        n = float(m.group(1).replace(",", ""))
        u = (m.group(2) or "").lower()
        n *= 1_000_000 if u in ("million", "m") else 1_000 if u in ("k", "thousand") else 1
        out.append(int(n))
    return out


def _by(facts: list[ResearchFact], *topics: str) -> list[ResearchFact]:
    return [f for f in facts if f.topic in topics]


def _indep(facts: list[ResearchFact]) -> list[ResearchFact]:
    return [f for f in facts if f.source_type == INDEPENDENT and f.confidence != "low"]


def assess(rec: Recommendation, needs: Needs, facts: list[ResearchFact] | None = None, *,
           timeline: str = "", config: CompatConfig | None = None) -> Compatibility:
    facts = list(facts or [])
    p, x = rec.profile, rec.listing
    off = [f for f in facts if f.source_type == "official"]
    cs: list[Criterion] = []

    # services
    if not (needs.services or needs.intent):
        cs.append(Criterion("services", UNKNOWN, "You haven't said which service you need yet.", "conversation"))
    elif rec.qualification == "core" or (rec.qualification == "category" and rec.matched_services):
        cs.append(Criterion("services", CONFIRMED, "Lists " + ", ".join(rec.matched_services or x.categories[:3]),
                            "AltruList listing"))
    elif rec.qualification == "related":
        cs.append(Criterion("services", POTENTIAL, "Offers an adjacent service, not the one you asked for.",
                            "AltruList listing"))
    else:
        cs.append(Criterion("services", INCOMPATIBLE if not rec.matched_services else POTENTIAL,
                            "The requested service isn't among the listed categories.", "AltruList listing"))

    # nonprofit experience
    ind_clients = _indep(_by(facts, "clients", "case_studies"))
    own = _by(off, "clients", "case_studies")
    if ind_clients:
        cs.append(Criterion("experience", CONFIRMED, ind_clients[0].text[:120], "independent source"))
    elif own or p.nonprofit_claims:
        cs.append(Criterion("experience", POTENTIAL, (own[0].text if own else p.nonprofit_claims[0])[:120],
                            "company's own statement" if own else "listing text (vendor claim)"))
    else:
        cs.append(Criterion("experience", UNKNOWN, "No nonprofit client experience stated.", "none found"))

    # specialization
    wanted = list(needs.specialties) + list(needs.inferred_specialties)
    if rec.specialty_hits:
        cs.append(Criterion("specialization", POTENTIAL, "Mentions " + ", ".join(rec.specialty_hits[:3]),
                            "listing text (vendor claim)"))
    elif wanted:
        svc_text = " ".join(f.text for f in _by(off, "services")).lower()
        hit = [w for w in wanted if w.lower() in svc_text]
        cs.append(Criterion("specialization", POTENTIAL if hit else UNKNOWN,
                            ("Website mentions " + ", ".join(hit[:3])) if hit else
                            "Nothing found about " + ", ".join(wanted[:2]) + ".",
                            "company website" if hit else "none found"))
    else:
        cs.append(Criterion("specialization", UNKNOWN, "No specialization requested.", "conversation"))

    # objectives (e.g. a funds-raised goal compared with published campaign sizes)
    goal = needs.goal.amount_usd if needs.goal else None
    if goal:
        sizes = [a for f in _by(off, "case_studies", "coverage", "clients") + [
            f for f in _indep(facts)] for a in amounts(f.text) if a >= 10_000]
        if sizes and max(sizes) >= goal:
            cs.append(Criterion("objectives", POTENTIAL,
                                f"Publishes results of ${max(sizes):,} or more, at or above your ${goal:,} goal.",
                                "company's own statement"))
        elif sizes:
            cs.append(Criterion("objectives", POTENTIAL,
                                f"Largest published figure is ${max(sizes):,}, below your ${goal:,} goal; ask "
                                "about campaigns of your size.", "company's own statement"))
        else:
            cs.append(Criterion("objectives", UNKNOWN, f"No published results near your ${goal:,} goal.",
                                "none found"))
    else:
        cs.append(Criterion("objectives", UNKNOWN, "Your project goal isn't set yet.", "conversation"))

    # organization size
    size = needs.org_size
    if size:
        blob = " ".join([x.description, " ".join(f.text for f in off)]).lower()
        if re.search(_SIZE_WORDS.get(size, "$^"), blob):
            cs.append(Criterion("size", POTENTIAL, f"Language suggests they work with {size} organizations.",
                                "listing/website text (vendor claim)"))
        else:
            cs.append(Criterion("size", UNKNOWN, f"Nothing says whether they work with {size} organizations.",
                                "none found"))
    else:
        cs.append(Criterion("size", UNKNOWN, "Your organization size isn't set.", "conversation"))

    # geography
    if not needs.locations:
        cs.append(Criterion("geography", UNKNOWN, "No location requested.", "conversation"))
    elif rec.location_match == "local":
        cs.append(Criterion("geography", CONFIRMED, f"Based in or serving {x.location or 'your area'}.",
                            "AltruList listing"))
    elif rec.location_match in ("state", "nationwide"):
        cs.append(Criterion("geography", CONFIRMED if rec.location_match == "state" else POTENTIAL,
                            "Serves your state." if rec.location_match == "state" else
                            "Says it works nationwide.", "AltruList listing"))
    else:
        cs.append(Criterion("geography", INCOMPATIBLE, "Not listed as serving your area; remote work may "
                            "still be possible, so ask.", "AltruList listing"))

    # budget (never assumed without published pricing)
    pr = [a for f in _by(off, "pricing") for a in amounts(f.text) if a >= 100]
    pr += [a for t in p.pricing_language for a in amounts(t) if a >= 100]
    b = needs.budget.amount_usd if needs.budget and needs.budget.amount_usd else None
    if b and pr:
        lo = min(pr)
        cs.append(Criterion("budget", POTENTIAL if lo <= b else INCOMPATIBLE,
                            f"Published figure ${lo:,} is {'within' if lo <= b else 'above'} your ~${b:,} "
                            "budget; it may not be the total cost.", "company's own statement"))
    elif b:
        cs.append(Criterion("budget", UNKNOWN, f"No published pricing, so fit with ~${b:,} can't be judged.",
                            "none found"))
    else:
        cs.append(Criterion("budget", UNKNOWN, "No budget set." if not needs.budget else
                            "Your budget isn't a specific amount.", "conversation"))

    # timeline
    cs.append(Criterion("timeline", UNKNOWN, (f"Your timeline ({timeline}) needs their confirmation of "
                                              "availability." if timeline else "No timeline set; availability "
                                              "isn't published."), "ask the company"))

    # qualifications
    corroborated = [f for f in _by(facts, "credentials") if f.verification in (V_CORROBORATED, V_HUMAN)]
    claimed = list(p.credential_claims) + [f.text for f in _by(off, "credentials")]
    if corroborated:
        cs.append(Criterion("qualifications", CONFIRMED, corroborated[0].text[:120], "independent source"))
    elif claimed:
        cs.append(Criterion("qualifications", POTENTIAL, "Claims: " + "; ".join(c[:60] for c in claimed[:2]),
                            "company's own statement (not verified)"))
    else:
        cs.append(Criterion("qualifications", UNKNOWN, "No credentials stated.", "none found"))

    # reviews (opinion; absence is never a penalty)
    if p.rating_count:
        cs.append(Criterion("reviews", CONFIRMED if p.rating >= 3.5 else INCOMPATIBLE,
                            f"{p.rating_count} review(s), average {p.rating:.1f}/5 (customer opinion, unverified).",
                            "AltruList reviews"))
    else:
        cs.append(Criterion("reviews", UNKNOWN, "No reviews yet (not a mark against them).", "AltruList reviews"))

    # verification
    cs.append(Criterion("verification", UNKNOWN if p.verification_status == "not_available" else CONFIRMED,
                        "AltruList doesn't verify provider credentials yet." if p.verification_status ==
                        "not_available" else f"Verification: {p.verification_status}.", "AltruList"))
    return Compatibility(x.id, x.name, tuple(cs), config or CompatConfig())


# ---- research feeds credibility (never from the company's own claims) -----------------------
def credibility_with_research(cred: Credibility, facts: list[ResearchFact]) -> Credibility:
    """Add validated, non-simulated research to the credibility assessment.

    Independent corroboration adds evidence and can lift 'unverified/insufficient' to 'limited'.
    The company's own website only adds *claims*; customer opinions never raise the level."""
    ind = [f for f in facts if f.source_type == INDEPENDENT and f.confidence != "low"]
    own = [f for f in facts if f.source_type == "official" and f.topic in ("credentials", "case_studies")]
    ops = [f for f in facts if f.source_type == CUSTOMER_OPINION]
    domains = {re.sub(r"^https?://(www\.)?", "", f.evidence_url).split("/")[0] for f in ind}
    evid = list(cred.independent_evidence)
    claims = list(cred.vendor_claims)
    gaps = list(cred.gaps)
    for f in ind[:3]:
        evid.append(f"{f.text[:110]} (independent source, retrieved {f.retrieved_on})")
    claims.extend(f"Website says: {f.text[:100]}" for f in own[:2])
    if ops:
        evid.append(f"{len(ops)} opinion(s) found on review sites (unverified, not counted as evidence)")
    level, summary = cred.level, cred.summary
    if len(domains) >= 2 and level in ("unverified", "insufficient"):
        level, summary = "limited", "Limited independent evidence (corroborated by outside sources)"
        gaps = [g for g in gaps if "independent" not in g.lower()]
    return replace(cred, level=level, summary=summary, independent_evidence=tuple(evid),
                   vendor_claims=tuple(claims), gaps=tuple(gaps))


def enrich(rec: Recommendation, facts: list[ResearchFact]) -> Recommendation:
    if not facts:
        return rec
    return replace(rec, credibility=credibility_with_research(rec.credibility, facts))


# ---- rendering -----------------------------------------------------------------------------
def render_assessment(c: Compatibility) -> str:
    lines = [f"Compatibility with your needs: {c.name}", c.summary, c.verdict, ""]
    for k in c.criteria:
        lines.append(f"{ICON[k.status]} - {k.label}: {k.detail} [{k.source}]")
    lines.append("")
    lines.append("These are classifications from the evidence found, not a guarantee. 'Potential' means the "
                 "company says so but nothing independent confirms it; 'unknown' means nothing was found.")
    return "\n".join(lines)


def render_table(items: list[Compatibility], only: str | None = None) -> str:
    keys = [only] if only in CRITERIA else list(CRITERIA)
    head = "| Criterion | " + " | ".join(i.name for i in items) + " |"
    sep = "|---|" + "---|" * len(items)
    rows = []
    for k in keys:
        cells = []
        for i in items:
            c = i.get(k)
            cells.append(f"{ICON[c.status]}: {c.detail}" if c else "?")
        rows.append(f"| {LABELS[k]} | " + " | ".join(cells) + " |")
    return "\n".join([head, sep, *rows])


def strengths_and_gaps(items: list[Compatibility]) -> list[str]:
    out = []
    for i in items:
        good = [c.label.lower() for c in i.criteria if c.status == CONFIRMED]
        bad = [c.label.lower() for c in i.criteria if c.status == INCOMPATIBLE]
        unk = [c.label.lower() for c in i.criteria if c.status == UNKNOWN]
        out.append(f"{i.name}: strengths - {', '.join(good) or 'none confirmed yet'}; "
                   f"concerns - {', '.join(bad) or 'none found'}; still to ask - {', '.join(unk[:5]) or 'nothing'}.")
    return out
