"""Central safety gates. All live/paid/outbound actions must pass through these.

Gates fail closed: emergency shutdown overrides everything.
"""

from __future__ import annotations

from .config import Settings


class SafetyError(RuntimeError):
    """Raised when an action is blocked by a safety gate."""


def _check_shutdown(s: Settings) -> None:
    if s.emergency_shutdown:
        raise SafetyError("Emergency shutdown is active; all external actions are blocked.")


def require_live(s: Settings) -> None:
    """Gate for any connection to a live external system (WordPress, Stripe, ...)."""
    _check_shutdown(s)
    if not s.live_integrations:
        raise SafetyError("Live integrations are disabled (ALTRULIST_LIVE_INTEGRATIONS).")


def require_paid_api(s: Settings) -> None:
    """Gate for paid application API calls (e.g. Anthropic)."""
    _check_shutdown(s)
    if not s.allow_paid_api_calls:
        raise SafetyError("Paid API calls are disabled (ALTRULIST_ALLOW_PAID_API_CALLS).")
    if not s.anthropic_api_key:
        raise SafetyError("ANTHROPIC_API_KEY is not configured.")


def require_email_sending(s: Settings, sent_today: int = 0) -> None:
    """Gate for outbound email. Human approval is checked separately by Letitia."""
    _check_shutdown(s)
    if not s.outbound_email_enabled:
        raise SafetyError("Outbound email is disabled (ALTRULIST_OUTBOUND_EMAIL_ENABLED).")
    if s.daily_email_limit <= 0:
        raise SafetyError("Daily email limit is 0; sending is not authorized.")
    if sent_today >= s.daily_email_limit:
        raise SafetyError("Daily email limit reached.")
