"""Controlled live web research for Truly (and, later, Letitia). See docs/RESEARCH.md.

Everything is OFF by default. Nothing in this package runs a live request unless the research
flags, live-integration gate (and, for paid search, the paid-API gate) and budgets all allow it.
"""

from .budget import ResearchBlocked, ResearchBudget, ResearchLimits
from .cache import ResearchCache, ResearchPolicy
from .fetch import FetchedPage, FetchError, SafeFetcher
from .models import Evidence, PublicContact, ResearchFact, ResearchResult
from .planner import Plan, plan
from .providers import AnthropicSearchProvider, DisabledProvider, FixtureSearchProvider, SearchHit
from .service import ResearchService, discover_external
from .shared import ExternalLeads, ProposalQueue

__all__ = [
    "AnthropicSearchProvider", "DisabledProvider", "Evidence", "ExternalLeads", "FetchError",
    "FetchedPage", "FixtureSearchProvider", "Plan", "ProposalQueue", "PublicContact", "ResearchBlocked",
    "ResearchBudget", "ResearchCache", "ResearchFact", "ResearchLimits", "ResearchPolicy",
    "ResearchResult", "ResearchService", "SafeFetcher", "SearchHit", "discover_external", "plan",
]
