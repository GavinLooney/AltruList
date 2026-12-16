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
