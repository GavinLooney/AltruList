"""Structured representation of what the user needs (the conversation's working memory)."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Budget:
    kind: str  # "amount" | "limited" | "pro_bono" | "flexible"
    amount_usd: int | None = None

    def describe(self) -> str:
        if self.kind == "amount" and self.amount_usd:
            return f"about ${self.amount_usd:,}"
        return {"limited": "limited budget", "pro_bono": "free / pro bono help",
                "flexible": "flexible budget"}.get(self.kind, self.kind)


@dataclass
class Needs:
    services: list[str] = field(default_factory=list)  # canonical directory category names
    keywords: list[str] = field(default_factory=list)  # other topical words from the user
    locations: list[str] = field(default_factory=list)  # lower-case place names
    budget: Budget | None = None
    preferences: list[str] = field(default_factory=list)  # local, remote_ok, small_firm
    org_size: str | None = None  # small | medium | large
    org_type: str | None = None  # e.g. "food bank"
    cause_terms: list[str] = field(default_factory=list)  # e.g. "education", "health"
    urgency: str | None = None

    @property
    def has_topic(self) -> bool:
        return bool(self.services or self.keywords)

    @property
    def is_empty(self) -> bool:
        return not (self.has_topic or self.locations or self.budget or self.preferences
                    or self.org_size or self.org_type or self.cause_terms or self.urgency)

    def search_text(self) -> str:
        """Query text for the directory search (service names + keywords + places)."""
        parts = [*self.services, *self.keywords]
        if self.locations:
            parts.append("in " + " ".join(self.locations[:1]))
        return " ".join(parts)

    def summary(self) -> dict[str, object]:
        """Anonymous, structured, human-readable view (safe to show the user or the LLM)."""
        return {
            "services": list(self.services),
            "keywords": list(self.keywords),
            "locations": [p.title() for p in self.locations],
            "budget": self.budget.describe() if self.budget else None,
            "preferences": list(self.preferences),
            "organization_size": self.org_size,
            "organization_type": self.org_type,
            "causes": list(self.cause_terms),
            "urgency": self.urgency,
        }
