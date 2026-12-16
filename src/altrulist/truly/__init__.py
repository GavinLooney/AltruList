"""Truly AI concierge: conversational, session-based, grounded in verified directory data.

Layers (see docs/TRULY.md): nlu (understand) -> matching + profile (evidence-based, explainable)
-> render (code-written vendor text with provenance) -> llm (optional generic intro only) ->
grounding (validate/audit). The language model never writes vendor-specific claims.
"""

from .dialogue import Reply, Truly
from .events import EventLog
from .llm import (
    AnthropicBackend,
    BudgetExceeded,
    BudgetGuard,
    IntroContext,
    LLMBackend,
    MockLLM,
    UsageTracker,
)
from .matching import MatchWeights, Recommendation
from .needs import Budget, Needs
from .session import SessionConfig, SessionStore

__all__ = [
    "AnthropicBackend",
    "Budget",
    "BudgetExceeded",
    "BudgetGuard",
    "EventLog",
    "IntroContext",
    "LLMBackend",
    "MatchWeights",
    "MockLLM",
    "Needs",
    "Recommendation",
    "Reply",
    "SessionConfig",
    "SessionStore",
    "Truly",
    "UsageTracker",
]
