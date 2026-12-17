"""Choose how much research a question deserves (cheapest sufficient level)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .cache import ResearchCache

L1_DIRECTORY, L2_OFFICIAL, L3_INDEPENDENT, L4_COMPARATIVE = 1, 2, 3, 4
LEVEL_NAMES = {1: "AltruList directory", 2: "official company website",
               3: "independent sources", 4: "comparative research"}

# question kind -> (needed level, topics)
KIND_TOPICS: dict[str, tuple[int, tuple[str, ...]]] = {
    "contact": (2, ("contact", "booking")),
    "contact_person": (2, ("contact", "leadership", "booking")),
    "booking": (2, ("booking", "contact")),
    "research_company": (2, ("services", "leadership", "clients", "coverage")),
    "leadership": (2, ("leadership",)),
    "services_detail": (2, ("services", "coverage")),
    "pricing": (2, ("pricing", "booking")),
    "credibility": (3, ("credentials", "reputation", "case_studies", "clients", "leadership")),
    "experience": (3, ("case_studies", "clients", "credentials", "services")),
    "reputation": (3, ("reputation", "news")),
    "compare_deep": (4, ("services", "credentials", "case_studies", "clients", "pricing", "reputation")),
    "draft_email": (2, ("contact", "booking", "leadership")),
    "consult_prep": (1, ()),
    "directory": (1, ()),
}


@dataclass
class Plan:
    kind: str
    wanted_level: int
    level: int
    topics: list[str]
    stale: list[str]
    reasons: list[str] = field(default_factory=list)
    use_network: bool = False
    limitations: list[str] = field(default_factory=list)


def plan(kind: str, *, company_ids: list[int], cache: ResearchCache, today: date,
         enabled: bool, search_enabled: bool, max_level: int, escalate: bool = False) -> Plan:
    need, topics = KIND_TOPICS.get(kind, (1, ()))
    if escalate:
        need = min(4, max(need, L3_INDEPENDENT))
    p = Plan(kind, need, need, list(topics), [])
    if need == L1_DIRECTORY:
        p.reasons.append("Answerable from the directory and what is already known.")
        return p
    stale = sorted({t for cid in company_ids for t in cache.stale_topics(cid, topics, today)})
    p.stale = stale
    if not stale:
        p.reasons.append("Fresh research for every needed topic is already stored; no new lookup.")
        return p
    if not enabled:
        p.level, p.use_network = L1_DIRECTORY, False
        p.limitations.append("Live research is switched off, so I'm using the directory listing"
                             + (" and earlier saved research" if any(cache.facts(c) for c in company_ids) else "")
                             + " only.")
        return p
    if need > max_level:
        p.level = max_level
        p.limitations.append(f"Deeper research (level {need}) isn't enabled right now; using level {max_level}.")
    if p.level >= L3_INDEPENDENT and not search_enabled:
        p.level = L2_OFFICIAL
        p.limitations.append("Independent web search isn't enabled, so I could not check sources "
                             "outside the company's own website.")
    p.use_network = p.level >= L2_OFFICIAL
    p.reasons.append(f"Needs {LEVEL_NAMES[need]}; "
                     f"{', '.join(stale)} not yet researched or out of date.")
    return p
