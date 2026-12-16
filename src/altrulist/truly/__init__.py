"""Truly AI concierge (Phase 1: grounding skeleton with a mock LLM backend).

Rule: vendor recommendations may only come from listings returned by the
directory client. The LLM never invents vendors.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from altrulist.common import Settings, require_paid_api
from altrulist.wordpress import DirectoryClient, Listing


class LLMBackend(Protocol):
    def reply(self, user_message: str, listings: list[Listing]) -> str: ...


class MockLLM:
    """Deterministic stand-in; makes no network calls."""

    def reply(self, user_message: str, listings: list[Listing]) -> str:
        if not listings:
            return "I couldn't find a matching provider in the AltruList directory."
        names = ", ".join(i.name for i in listings)
        return f"Here are matching AltruList providers: {names}."


class AnthropicLLM:
    """Placeholder for the real backend. Gated; not implemented in Phase 1."""

    def __init__(self, settings: Settings) -> None:
        require_paid_api(settings)
        raise NotImplementedError("Anthropic backend is not implemented (Phase 1).")


@dataclass
class TrulyResponse:
    text: str
    listings: list[Listing] = field(default_factory=list)


class Truly:
    def __init__(self, directory: DirectoryClient, llm: LLMBackend) -> None:
        self._directory = directory
        self._llm = llm
        self.history: list[tuple[str, str]] = []

    def ask(self, message: str) -> TrulyResponse:
        found = self._directory.search(message, limit=5)
        text = self._llm.reply(message, found)
        self.history.append(("user", message))
        self.history.append(("truly", text))
        return TrulyResponse(text=text, listings=found)
