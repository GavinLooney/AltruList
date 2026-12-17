"""Build the research stack from settings. Safe by default: with no flags set, nothing live runs.

Official-site retrieval needs RESEARCH_ENABLED + ALTRULIST_LIVE_INTEGRATIONS. Independent web
search additionally needs RESEARCH_WEB_SEARCH_ENABLED, the paid-API gate, a model, model prices,
and non-zero research budgets; if any is missing the search provider stays disabled.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from ..common import SafetyError, Settings
from .budget import ResearchBudget, ResearchLimits
from .cache import ResearchCache, ResearchPolicy
from .fetch import SafeFetcher
from .providers import AnthropicSearchProvider, DisabledProvider
from .service import ResearchService
from .shared import ExternalLeads, ProposalQueue

DEFAULT_DIR = Path("data/local")  # git-ignored


@dataclass
class ResearchStack:
    service: ResearchService
    proposals: ProposalQueue
    leads: ExternalLeads
    settings: Settings
    search_error: str = ""

    def gate(self) -> tuple[bool, bool]:
        """(official-site research allowed, independent search allowed), evaluated live so the
        emergency switch and dashboard toggle take effect immediately."""
        s = self.service
        base = (self.settings.research_enabled and self.settings.live_integrations
                and not self.settings.emergency_shutdown and s.budget.enabled
                and not s.budget.is_shutdown())
        search = bool(base and getattr(s.search_provider, "paid", False))
        return bool(base), search


def build_research(settings: Settings, *, tracker: object | None = None, directory: Path = DEFAULT_DIR,
                   persist: bool = True) -> ResearchStack:
    limits = ResearchLimits.from_settings(settings)
    budget = ResearchBudget(limits, is_shutdown=lambda: settings.emergency_shutdown,
                            log_path=(directory / "research_usage.jsonl") if persist else None)
    cache = ResearchCache(settings.research_cache_path if persist else None,
                          ResearchPolicy.from_settings(settings.research_ttl_days))
    search_error = ""
    provider: object = DisabledProvider()
    if settings.research_web_search_enabled:
        try:
            provider = AnthropicSearchProvider(settings, budget, tracker=tracker)
        except SafetyError as e:  # a missing gate keeps search off; say why on the dashboard
            search_error = str(e)
    svc = ResearchService(cache, budget, SafeFetcher(clock=time.time), provider)  # type: ignore[arg-type]
    queue = ProposalQueue(directory / "research_proposals.json" if persist else None)
    svc.proposals = queue
    return ResearchStack(svc, queue, ExternalLeads(directory / "external_leads.json" if persist else None),
                         settings, search_error)
