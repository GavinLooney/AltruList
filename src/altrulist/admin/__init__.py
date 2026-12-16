"""Admin module (Phase 1: agent registry + status snapshot; no web UI yet).

The future dashboard must require authentication; nothing here is network-exposed.
"""

from __future__ import annotations

from altrulist.common import Settings

AGENTS = ("truly", "letitia")


class AgentRegistry:
    """Enable/disable switches. Agents default to disabled (fail closed)."""

    def __init__(self) -> None:
        self._enabled = {name: False for name in AGENTS}

    def set_enabled(self, name: str, enabled: bool) -> None:
        if name not in self._enabled:
            raise KeyError(f"Unknown agent: {name}")
        self._enabled[name] = enabled

    def is_enabled(self, name: str, settings: Settings | None = None) -> bool:
        if settings is not None and settings.emergency_shutdown:
            return False
        return self._enabled[name]


def system_status(settings: Settings, registry: AgentRegistry) -> dict[str, object]:
    return {
        "environment": settings.env,
        "live_integrations": settings.live_integrations,
        "paid_api_calls": settings.allow_paid_api_calls,
        "outbound_email": settings.outbound_email_enabled,
        "emergency_shutdown": settings.emergency_shutdown,
        "agents": {n: registry.is_enabled(n, settings) for n in AGENTS},
    }


def truly_dashboard(
    settings: Settings,
    *,
    sync_log: object | None = None,
    usage: object | None = None,
    events: object | None = None,
    category_counts: dict[str, int] | None = None,
    stale_after_hours: float = 48.0,
    now: float | None = None,
) -> dict[str, object]:
    """Data feed for the future dashboard (Phase 4): sync health, spend, demand, feedback.

    Arguments are the live objects (SyncLog, UsageTracker, EventLog) so this module needs no
    imports from them. Everything returned is aggregate or operational, never user content.
    """
    import time

    now = time.time() if now is None else now
    out: dict[str, object] = {"environment": settings.env,
                              "emergency_shutdown": settings.emergency_shutdown}
    last = sync_log.last() if sync_log is not None else None  # type: ignore[attr-defined]
    if last is None:
        out["sync"] = {"status": "never_run", "healthy": False}
    else:
        age_h = (now - float(last["finished_at"])) / 3600  # type: ignore[arg-type]
        out["sync"] = {
            "status": last["status"], "age_hours": round(age_h, 1),
            "healthy": last["status"] == "ok" and age_h <= stale_after_hours,
            "added": len(last["added"]), "updated": len(last["updated"]),  # type: ignore[arg-type]
            "removed_or_unpublished": len(last["removed_or_unpublished"]),  # type: ignore[arg-type]
            "total_listings": last["total_after"], "error": last["error"],
            "needs_attention": last["status"] in {"suspicious", "failed"},
        }
    if usage is not None:
        today = usage.today()  # type: ignore[attr-defined]
        out["llm_usage_today"] = {
            **today, "token_budget": settings.anthropic_daily_token_budget,
            "usd_budget": settings.anthropic_daily_usd_budget,
            "paid_calls_enabled": settings.allow_paid_api_calls,
        }
    if events is not None:
        out["recommendations"] = events.recommendation_summary()  # type: ignore[attr-defined]
        out["feedback"] = events.feedback_summary()  # type: ignore[attr-defined]
        out["unmet_demand"] = events.demand_priorities()[:10]  # type: ignore[attr-defined]
        out["safety_events"] = events.counts("safety")  # type: ignore[attr-defined]
        if category_counts is not None:
            from altrulist.letitia import recruitment_priorities
            out["recruitment_priorities"] = recruitment_priorities(
                events.demand_priorities(), category_counts)[:10]  # type: ignore[attr-defined]
    return out
