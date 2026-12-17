"""Research data model: evidence, facts, contacts. Every material claim carries its evidence."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

# What kind of statement is this? (never collapse these in customer-facing text)
LISTING = "listing"                  # approved AltruList listing information
OFFICIAL = "official"                # company-controlled source: the company's own claim
INDEPENDENT = "independent"          # third-party information (news, associations, directories)
CUSTOMER_OPINION = "customer_opinion"
VERIFIED_QUALIFICATION = "verified_qualification"  # confirmed with the issuing body (never set by code today)
UNVERIFIED = "unverified_claim"
AI_ANALYSIS = "ai_analysis"          # Truly's own synthesis, not a source
UNKNOWN = "unknown"

SOURCE_TYPES = (LISTING, OFFICIAL, INDEPENDENT, CUSTOMER_OPINION, VERIFIED_QUALIFICATION,
                UNVERIFIED, AI_ANALYSIS, UNKNOWN)
SOURCE_LABELS = {
    LISTING: "AltruList listing", OFFICIAL: "company website (company's own statement)",
    INDEPENDENT: "independent source", CUSTOMER_OPINION: "customer opinion",
    VERIFIED_QUALIFICATION: "verified qualification", UNVERIFIED: "unverified claim",
    AI_ANALYSIS: "Truly's analysis", UNKNOWN: "unknown",
}

# Verification status of a source/fact. Nothing in this phase reaches "verified" automatically.
V_UNVERIFIED, V_CORROBORATED, V_HUMAN, V_CONFLICT = "unverified", "corroborated", "verified_by_human", "conflicting"

TOPICS = ("contact", "pricing", "leadership", "services", "case_studies", "reputation", "news",
          "credentials", "booking", "clients", "coverage")

# Default freshness policy in days (configurable; see ResearchPolicy)
DEFAULT_TTL_DAYS = {
    "contact": 14.0, "booking": 14.0, "pricing": 14.0,
    "leadership": 90.0, "services": 90.0, "credentials": 120.0, "coverage": 120.0,
    "clients": 180.0, "case_studies": 365.0, "reputation": 30.0, "news": 30.0,
}


@dataclass(frozen=True)
class Evidence:
    """One retrieved source supporting one or more facts about one company."""
    company_id: int
    url: str
    title: str
    source_type: str
    retrieved_on: str  # ISO date
    content_hash: str
    published: str = ""  # publication date if the source states one
    supporting_text: str = ""  # short excerpt (<=240 chars) copied from the source
    verification: str = V_UNVERIFIED
    confidence: str = "medium"  # low | medium | high (identity + source quality)
    simulated: bool = False  # True for test fixtures; never shown as live research

    def to_dict(self) -> dict[str, object]:
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, d: dict[str, object]) -> Evidence:
        keys = cls.__dataclass_fields__
        return cls(**{k: d[k] for k in keys if k in d})  # type: ignore[arg-type]


@dataclass(frozen=True)
class ResearchFact:
    company_id: int
    topic: str
    text: str  # the extracted information, short and plain
    evidence_url: str  # must match an Evidence.url
    source_type: str
    retrieved_on: str
    confidence: str = "medium"
    verification: str = V_UNVERIFIED
    extra: tuple[tuple[str, str], ...] = ()  # structured parts, e.g. (("name","..."),("title","..."))

    def to_dict(self) -> dict[str, object]:
        d = dict(self.__dict__)
        d["extra"] = [list(x) for x in self.extra]
        return d

    @classmethod
    def from_dict(cls, d: dict[str, object]) -> ResearchFact:
        d = dict(d)
        d["extra"] = tuple((str(a), str(b)) for a, b in d.get("extra", ()))  # type: ignore[union-attr]
        return cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})  # type: ignore[arg-type]

    def extra_dict(self) -> dict[str, str]:
        return dict(self.extra)


@dataclass(frozen=True)
class PublicContact:
    """A BUSINESS contact channel the company itself publishes on a page we retrieved.
    Only built from retrieved evidence; never guessed, never taken from the WordPress API."""
    company_id: int
    kind: str  # email | phone | form | booking | address | website | listing
    value: str
    url: str  # page it was published on
    label: str = ""  # e.g. "General inquiries", "Jane Doe, President"
    person: str = ""
    title: str = ""
    retrieved_on: str = ""
    source_type: str = OFFICIAL
    simulated: bool = False


@dataclass
class Conflict:
    company_id: int
    topic: str
    values: list[tuple[str, str]]  # (value, source url)
    note: str = ""


@dataclass
class ResearchResult:
    company_id: int
    level_requested: int
    level_used: int
    facts: list[ResearchFact] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    contacts: list[PublicContact] = field(default_factory=list)
    conflicts: list[Conflict] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)  # plain-language, shown to the customer
    from_cache: bool = False
    searches: int = 0
    pages: int = 0
    cost_usd: float = 0.0
    identity: str = "unchecked"  # confirmed | uncertain | mismatch | unchecked
    live: bool = False  # True only when at least one live retrieval happened
    simulated: bool = False

    def facts_for(self, *topics: str) -> list[ResearchFact]:
        return [f for f in self.facts if f.topic in topics]


def today_iso(d: date | None = None) -> str:
    return (d or date.today()).isoformat()
