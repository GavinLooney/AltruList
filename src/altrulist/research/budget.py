"""Research spending and rate controls (searches, pages, depth, concurrency, dollars).

Reuses the project's emergency-shutdown semantics: when shut down, nothing external runs.
The paid part is only web search ($ per search) and model tokens; official-site fetching is free
but still counted and capped.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path


class ResearchBlocked(RuntimeError):
    """A research limit or gate stopped the action. The message is customer-safe."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class ResearchLimits:
    searches_per_conversation: int = 3
    searches_per_day: int = 50
    pages_per_request: int = 4
    max_level: int = 2
    concurrency: int = 2
    usd_per_conversation: float = 0.0
    usd_per_day: float = 0.0
    usd_per_month: float = 0.0
    search_cost_usd: float = 0.01
    max_output_tokens: int = 700
    max_attempts: int = 2

    @classmethod
    def from_settings(cls, s: object) -> ResearchLimits:
        g = lambda n: getattr(s, n)
        return cls(g("research_searches_per_conversation"), g("research_searches_per_day"),
                   g("research_pages_per_request"), g("research_max_level"), g("research_concurrency"),
                   g("research_usd_per_conversation"), g("research_usd_per_day"),
                   g("research_usd_per_month"), g("research_search_cost_usd"),
                   g("research_max_output_tokens"), g("anthropic_max_attempts"))

    def update(self, **changes: float) -> dict[str, object]:
        """Dashboard control: change limits at runtime (validated, non-negative)."""
        for k, v in changes.items():
            if k not in self.__dataclass_fields__:
                raise KeyError(k)
            cur = getattr(self, k)
            v = type(cur)(v)
            if v < 0:
                raise ValueError(f"{k} must be >= 0")
            if k == "max_level":
                v = max(1, min(4, int(v)))
            if k == "max_attempts":
                v = max(1, min(3, int(v)))
            setattr(self, k, v)
        return asdict(self)


class ResearchBudget:
    def __init__(self, limits: ResearchLimits, *, clock: Callable[[], float] = time.time,
                 is_shutdown: Callable[[], bool] = lambda: False, log_path: str | Path | None = None) -> None:
        self.limits, self.clock, self.is_shutdown = limits, clock, is_shutdown
        self.events: list[dict[str, object]] = []
        self.log_path = Path(log_path) if log_path else None
        self._lock = threading.Lock()
        self._active = 0
        self.enabled = True  # dashboard switch (separate from configuration flags)
        self.denials: dict[str, int] = {}
        if self.log_path and self.log_path.exists():  # spend history survives restarts
            for line in self.log_path.read_text(encoding="utf-8").splitlines()[-20000:]:
                try:
                    r = json.loads(line)
                    if isinstance(r, dict) and "day" in r and "kind" in r and "usd" in r:
                        r.setdefault("conv", "")
                        self.events.append(r)
                except ValueError:
                    continue

    # ---- accounting -----------------------------------------------------------------------
    def _day(self) -> str:
        return time.strftime("%Y-%m-%d", time.gmtime(self.clock()))

    def _month(self) -> str:
        return time.strftime("%Y-%m", time.gmtime(self.clock()))

    def record(self, kind: str, conv: str, usd: float = 0.0, **extra: object) -> None:
        rec = {"ts": round(self.clock(), 1), "day": self._day(), "kind": kind, "conv": conv[:12],
               "usd": round(usd, 6), **extra}
        with self._lock:
            self.events.append(rec)
            self.events = self.events[-20000:]
        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, separators=(",", ":")) + "\n")

    def _sum(self, pred: Callable[[dict[str, object]], bool], key: str = "usd") -> float:
        return sum(float(e[key]) for e in self.events if pred(e))  # type: ignore[arg-type]

    def count(self, kind: str, *, conv: str | None = None, day: bool = False) -> int:
        d = self._day()
        return sum(1 for e in self.events if e["kind"] == kind
                   and (conv is None or e["conv"] == conv[:12]) and (not day or e["day"] == d))

    def spend(self, scope: str, conv: str = "") -> float:
        d, m = self._day(), self._month()
        if scope == "conversation":
            return self._sum(lambda e: e["conv"] == conv[:12])
        if scope == "day":
            return self._sum(lambda e: e["day"] == d)
        return self._sum(lambda e: str(e["day"]).startswith(m))

    # ---- gates ----------------------------------------------------------------------------
    def _deny(self, code: str, msg: str) -> ResearchBlocked:
        self.denials[code] = self.denials.get(code, 0) + 1
        return ResearchBlocked(code, msg)

    def check_active(self) -> None:
        if self.is_shutdown():
            raise self._deny("shutdown", "Emergency shutdown is active, so I can't do live research.")
        if not self.enabled:
            raise self._deny("disabled", "Live research is switched off right now.")

    def check_level(self, level: int) -> int:
        if level > self.limits.max_level:
            raise self._deny("level", f"Research is limited to level {self.limits.max_level} "
                             "right now.")
        return level

    def check_search(self, conv: str, worst_case_usd: float) -> None:
        self.check_active()
        lim = self.limits
        if self.count("search", conv=conv) >= lim.searches_per_conversation:
            raise self._deny("searches_conversation", "I've reached this conversation's limit for "
                             "web searches.")
        if self.count("search", day=True) >= lim.searches_per_day:
            raise self._deny("searches_day", "Today's web search allowance is used up.")
        for scope, cap in (("conversation", lim.usd_per_conversation), ("day", lim.usd_per_day),
                           ("month", lim.usd_per_month)):
            if cap <= 0 or self.spend(scope, conv) + worst_case_usd > cap:
                raise self._deny(f"usd_{scope}", "The research budget for paid web search is "
                                 "exhausted (or not set), so I can't search the web right now.")

    def check_page(self, used_in_request: int) -> None:
        self.check_active()
        if used_in_request >= self.limits.pages_per_request:
            raise self._deny("pages", "Page limit for one research request reached.")

    @contextmanager
    def slot(self) -> Iterator[None]:
        with self._lock:
            if self._active >= self.limits.concurrency:
                raise self._deny("busy", "Research is busy with other requests; please try again "
                                 "in a moment.")
            self._active += 1
        try:
            yield
        finally:
            with self._lock:
                self._active -= 1

    # ---- reporting ------------------------------------------------------------------------
    def snapshot(self) -> dict[str, object]:
        d = self._day()
        by_kind: dict[str, int] = {}
        for e in self.events:
            by_kind[str(e["kind"])] = by_kind.get(str(e["kind"]), 0) + 1
        return {"enabled": self.enabled, "limits": asdict(self.limits),
                "requests": by_kind.get("request", 0), "searches": by_kind.get("search", 0),
                "pages": by_kind.get("page", 0), "failed": by_kind.get("failed", 0),
                "searches_today": self.count("search", day=True),
                "usd_today": round(self.spend("day"), 4), "usd_month": round(self.spend("month"), 4),
                "usd_total": round(self._sum(lambda e: True), 4),
                "tokens_usd_today": round(self._sum(lambda e: e["day"] == d and e["kind"] == "tokens"), 4),
                "denials": dict(self.denials), "active": self._active}
