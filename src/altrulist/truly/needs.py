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
class Goal:
    """What the customer wants to achieve (e.g. raise $1,000,000). NOT a consulting budget."""
    kind: str  # "raise_funds"
    amount_usd: int | None = None

    def describe(self) -> str:
        if self.kind == "raise_funds":
            return f"raise ${self.amount_usd:,}" if self.amount_usd else "raise funds"
        return self.kind


@dataclass
class Needs:
    intent: str | None = None  # service family key (taxonomy.FAMILIES), from the customer's goal
    goal: Goal | None = None
    specialties: list[str] = field(default_factory=list)  # stated by the customer
    inferred_specialties: list[str] = field(default_factory=list)  # guessed from the goal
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
        return bool(self.services or self.keywords or self.intent)

    @property
    def is_empty(self) -> bool:
        return not (self.has_topic or self.goal or self.locations or self.budget or self.preferences
                    or self.org_size or self.org_type or self.cause_terms or self.urgency)

    @property
    def intent_label(self) -> str:
        from .taxonomy import FAMILIES
        return FAMILIES[self.intent].label if self.intent in FAMILIES else ""

    def search_text(self) -> str:
        """Query text for the directory search (service names + keywords + places)."""
        parts = [*self.services, *self.keywords]
        if self.intent and not parts:
            from .taxonomy import FAMILIES
            parts = list(FAMILIES[self.intent].core)
        if self.locations:
            parts.append("in " + " ".join(self.locations[:1]))
        return " ".join(parts)

    def natural_summary(self) -> str:
        """Plain-English statement of what the customer needs (no keyword lists)."""
        who = {"small": "a small nonprofit", "medium": "a mid-sized nonprofit",
               "large": "a large nonprofit"}.get(self.org_size or "", "")
        if self.org_type:
            who = f"{who.replace(' nonprofit', '')} {self.org_type}".strip() if who else \
                f"a {self.org_type}"
        what = self.intent_label or (", ".join(self.services[:3]) if self.services else "")
        if not what and self.keywords:
            what = " ".join(self.keywords[:3])
        parts: list[str] = []
        if who and what:
            parts.append(f"You're {who} looking for {what}")
        elif what:
            parts.append(f"You're looking for {what}")
        elif who:
            parts.append(f"You're {who}")
        if self.goal:
            parts[0:1] = [(parts[0] if parts else "You") + f" to {self.goal.describe()}"]
        extra: list[str] = []
        if self.locations:
            extra.append("in " + " and ".join(p.title() for p in self.locations))
        if self.budget:
            b = self.budget.describe()
            extra.append(f"with a budget of {b[6:]}" if b.startswith("about ") else f"with a {b}")
        if self.preferences:
            names = {"local": "in-person help", "remote_ok": "remote help is fine",
                     "small_firm": "a small firm"}
            extra.append("preferring " + ", ".join(names.get(p, p) for p in self.preferences))
        if self.cause_terms:
            extra.append("focused on " + ", ".join(self.cause_terms))
        if self.urgency:
            extra.append("on a tight timeline")
        if not parts and extra:
            parts.append("You're looking for providers")
        if not parts:
            return ""
        return parts[0] + (" " + ", ".join(extra) if extra else "") + "."

    def summary(self) -> dict[str, object]:
        """Anonymous, structured view (safe to show the user or the LLM)."""
        return {
            "text": self.natural_summary(),
            "intent": self.intent_label or None,
            "goal": self.goal.describe() if self.goal else None,
            "specialties": [*self.specialties, *self.inferred_specialties],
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
