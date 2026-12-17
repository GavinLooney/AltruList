"""Service taxonomy: what a customer is trying to achieve -> which listed services qualify.

Keyword matching cannot tell that "raise $1 million" means *fundraising consulting*. This module
maps goals and need-phrases to a service family. A family has:
  core     categories that directly deliver the service (a provider listing one qualifies)
  related  adjacent categories (shown only as partial fits, and only if core providers are scarce)
Providers that list none of these never qualify, whatever else their profile text says.
Specialties (capital campaign, major gifts...) refine ranking inside the qualified set.
Everything is data: extend it here, not in the ranking code.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Family:
    key: str
    label: str  # "fundraising consulting"
    triggers: tuple[str, ...]
    core: tuple[str, ...]
    related: tuple[str, ...] = ()
    specialties: dict[str, str] = field(default_factory=dict)  # label -> regex over vendor text
    clarifier: str = ""

    def pattern(self) -> re.Pattern[str]:
        return re.compile("|".join(self.triggers), re.IGNORECASE)


FUNDRAISING = Family(
    "fundraising", "fundraising consulting",
    triggers=(r"\bfund[- ]?rais\w*", r"\b(raise|raising|raised)\b.{0,30}(money|funds?|capital|\$|\d)",
              r"\bcapital campaigns?\b", r"\bmajor (gift|donor)s?\b", r"\bannual (fund|giving)\b",
              r"\bdevelopment (consult\w*|strategy|plan|program|office)\b",
              r"\bdonor (cultivation|prospect\w*|development|base)\b",
              r"\bendowment (campaign|drive)\b", r"\bfeasibility stud\w*",
              r"\b(get|secure|bring in|attract) (more )?(donations|donors|gifts)\b"),
    core=("Campaign Management", "Feasibility and Planning Studies",
          "Philanthropic Advisory Services", "Interim Development Support", "Development Audits"),
    related=("Planned Giving", "Donor Engagement", "Wealth Screening", "Case Statements",
             "Development Writing", "Direct Response", "Electronic Giving Campaigns",
             "Crowdfunding", "Grant Writing"),
    specialties={
        "capital campaigns": r"capital campaign|capital fundrais|campaign (counsel|management)",
        "major gifts": r"major gift|major donor|principal gift",
        "annual giving": r"annual (fund|giving|campaign)",
        "planned giving": r"planned giving|bequest|legacy giving",
        "feasibility studies": r"feasibility",
        "donor research": r"wealth screening|prospect research|donor research",
        "grants": r"\bgrants?\b|grant writ",
        "endowment": r"endowment",
        "online giving": r"online (giving|fundrais)|electronic giving|crowdfunding|peer[- ]to[- ]peer",
        "direct mail": r"direct (mail|response)|appeal",
    },
    clarifier="Is this for a capital campaign, an annual fund, major gifts, or something else?",
)
MARKETING = Family(
    "marketing", "marketing and communications",
    triggers=(r"\bbrand(ing)?\b", r"\b(get|spread) the word\b", r"\bawareness\b",
              r"\bmarketing (plan|strategy|help)\b", r"\bcommunications? (plan|strategy|help)\b"),
    core=("Communications and Marketing", "Public Relations", "Social Media"),
    related=("Design", "Video Production", "SEO"),
    clarifier="Are you after strategy, social media, press coverage, or design work?",
)
FINANCE = Family(
    "finance", "accounting and finance",
    triggers=(r"\bfinancial (statements?|reporting|management)\b", r"\bform 990\b", r"\b990s?\b",
              r"\bour books\b", r"\bpayroll\b", r"\bnonprofit accounting\b", r"\bannual audit\b"),
    core=("Tax and Accounting Services", "Bookkeeping", "Auditors", "Finance Automation"),
    related=("Investments and Endowment Management",),
)
LEADERSHIP = Family(
    "leadership", "executive search and leadership hiring",
    triggers=(r"\bhire (a |an |our |new )?(executive director|ceo|president|director|leader)\b",
              r"\b(executive director|ceo) (search|transition|vacancy)\b",
              r"\bleadership (search|transition|succession)\b", r"\bsuccession planning\b"),
    core=("Executive Search",),
    related=("Human Resources", "Coaching and Mentoring"),
)
GOVERNANCE = Family(
    "governance", "board and governance support",
    triggers=(r"\b(board (development|governance|training|retreat)|governance)\b",
              r"\bboard members?\b.{0,40}(engage|recruit|train|improve)"),
    core=("Governance Consulting", "Training (Board, Staff, Volunteer)"),
    related=("Strategic Planning", "Coaching and Mentoring"),
)
FAMILIES: dict[str, Family] = {f.key: f for f in (FUNDRAISING, MARKETING, FINANCE, LEADERSHIP,
                                                  GOVERNANCE)}


def detect_family(text: str) -> Family | None:
    """The family whose trigger appears first in the text (None if no goal phrase matches)."""
    best: tuple[int, Family] | None = None
    for fam in FAMILIES.values():
        m = fam.pattern().search(text)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), fam)
    return best[1] if best else None


def detect_specialties(fam: Family, text: str) -> list[str]:
    return [label for label, rx in fam.specialties.items() if re.search(rx, text, re.IGNORECASE)]


def specialty_hits(fam: Family, wanted: list[str], corpus: str) -> list[str]:
    return [s for s in wanted if (rx := fam.specialties.get(s)) and re.search(rx, corpus, re.IGNORECASE)]


def infer_specialties(fam: Family, goal_usd: int | None) -> list[str]:
    """Reasonable guesses from the stated goal; always shown to the user as inferred."""
    if fam.key == "fundraising" and goal_usd and goal_usd >= 500_000:
        return ["capital campaigns", "feasibility studies"]
    return []
