"""Stripe integration (Phase 1: pricing model + mock only).

Named stripe_integration to avoid shadowing the official `stripe` package.
Existing Stripe products/prices/subscriptions are UNVERIFIED; nothing here
creates or changes anything in Stripe.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from altrulist.common import Settings, require_live


@dataclass(frozen=True)
class Plan:
    key: str
    interval: str  # "month" | "year"
    price_cents: int
    compare_at_cents: int | None = None  # crossed-out price shown in UI

    @property
    def savings_cents(self) -> int:
        return (self.compare_at_cents or self.price_cents) - self.price_cents

    @property
    def savings_percent(self) -> int:
        if not self.compare_at_cents:
            return 0
        return round(100 * self.savings_cents / self.compare_at_cents)


MONTHLY = Plan("monthly", "month", 500)
ANNUAL = Plan("annual", "year", 5000, compare_at_cents=MONTHLY.price_cents * 12)
PLANS = {p.key: p for p in (MONTHLY, ANNUAL)}


class BillingClient(Protocol):
    def create_checkout_session(self, plan_key: str, customer_email: str) -> str: ...


class MockBillingClient:
    def create_checkout_session(self, plan_key: str, customer_email: str) -> str:
        if plan_key not in PLANS:
            raise ValueError(f"Unknown plan: {plan_key}")
        return f"mock://checkout/{plan_key}"


class LiveBillingClient:
    def __init__(self, settings: Settings) -> None:
        require_live(settings)
        raise NotImplementedError("Live Stripe client is not implemented (Phase 1).")
