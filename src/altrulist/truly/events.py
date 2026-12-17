"""Anonymous, structured analytics: unmet demand, recommendations, feedback, safety counts.

Privacy by construction: each event type has a closed whitelist of fields (small enums, a day,
a category name, a state-level region, listing ids). There is NO field for session ids, user
text, names, organisations, cities, emails, or timestamps finer than a day. Unknown fields raise.
Letitia reads only the aggregates.
"""

from __future__ import annotations

import json
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path

DEFAULT_EVENT_LOG = Path("data/local/truly_events.jsonl")  # git-ignored

DEMAND_REASONS = ("empty_category", "no_match", "out_of_area", "thin_results")
FEEDBACK_REASONS = ("irrelevant", "wrong_location", "too_expensive", "not_enough_info",
                    "outdated", "other", "helpful")
SAFETY_CATEGORIES = ("override", "reveal_prompt", "roleplay", "fabricate", "pay_to_rank",
                     "harvest_contacts", "guarantee", "bulk_contacts", "injection_content")

FOLLOWUP_KINDS = ("contact", "contact_person", "booking", "research_company", "leadership",
                  "services_detail", "pricing", "credibility", "experience", "reputation",
                  "draft_email", "consult_prep", "proposal_eval", "advice", "select", "reject",
                  "compare_deep", "directory", "external", "compat", "rfp")
RESEARCH_OUTCOMES = ("cache", "live", "blocked", "disabled", "failed", "partial")

BANDS = ("unstated", "limited_or_free", "under_5k", "5k_to_25k", "25k_to_100k", "100k_to_1m",
         "over_1m")


def band(amount: int | None, kind: str | None = None) -> str:
    """Coarse money band; exact figures are never stored."""
    if kind in {"limited", "pro_bono"}:
        return "limited_or_free"
    if not amount:
        return "unstated"
    for limit, name in ((5_000, "under_5k"), (25_000, "5k_to_25k"), (100_000, "25k_to_100k"),
                        (1_000_000, "100k_to_1m")):
        if amount < limit:
            return name
    return "over_1m"


_SCHEMAS: dict[str, dict[str, Callable[[object], bool]]] = {
    "demand": {
        "category": lambda v: isinstance(v, str) and len(v) <= 80,
        "region": lambda v: isinstance(v, str) and len(v) <= 40,
        "reason": lambda v: v in DEMAND_REASONS,
    },
    "recommendation": {
        "category": lambda v: isinstance(v, str) and len(v) <= 80,
        "n_results": lambda v: isinstance(v, int) and 0 <= v <= 50,
        "top_ids": lambda v: isinstance(v, list) and len(v) <= 5 and all(isinstance(i, int)
                                                                          for i in v),
        "had_local": lambda v: isinstance(v, bool),
        "clarified": lambda v: isinstance(v, bool),
    },
    "feedback": {
        "listing_id": lambda v: isinstance(v, int),
        "helpful": lambda v: isinstance(v, bool),
        "reason": lambda v: v in FEEDBACK_REASONS,
    },
    "requirement": {  # what customers ask for, in coarse bands only
        "category": lambda v: isinstance(v, str) and len(v) <= 80,
        "region": lambda v: isinstance(v, str) and len(v) <= 40,
        "org_size": lambda v: v in ("small", "medium", "large", "unstated"),
        "budget_band": lambda v: v in BANDS,
        "goal_band": lambda v: v in BANDS,
        "urgent": lambda v: isinstance(v, bool),
    },
    "safety": {"category": lambda v: v in SAFETY_CATEGORIES},
    "followup": {  # what customers ask about after seeing results (no text, no company names)
        "kind": lambda v: v in FOLLOWUP_KINDS,
        "outcome": lambda v: v in ("answered", "needs_clarification", "refused", "no_context"),
    },
    "research": {
        "level": lambda v: isinstance(v, int) and 1 <= v <= 4,
        "outcome": lambda v: v in RESEARCH_OUTCOMES,
        "topics": lambda v: isinstance(v, int) and 0 <= v <= 12,
    },
    "site_question": {"topic": lambda v: isinstance(v, str) and len(v) <= 40},
}


def _day(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(ts))


class EventLog:
    def __init__(self, path: str | Path | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self.path = Path(path) if path else None
        self._clock = clock
        self.events: list[dict[str, object]] = []

    def record(self, type_: str, **fields: object) -> dict[str, object]:
        schema = _SCHEMAS.get(type_)
        if schema is None:
            raise ValueError(f"Unknown event type: {type_}")
        if set(fields) - set(schema):
            raise ValueError(f"Fields not allowed for {type_}: {sorted(set(fields) - set(schema))}")
        for k, check in schema.items():
            if k in fields and not check(fields[k]):
                raise ValueError(f"Invalid value for {type_}.{k}")
        event: dict[str, object] = {"type": type_, "day": _day(self._clock()), **fields}
        self.events.append(event)
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(event, separators=(",", ":")) + "\n")
        return event

    @classmethod
    def load(cls, path: str | Path) -> EventLog:
        log = cls(path)
        try:
            for ln in Path(path).read_text(encoding="utf-8").splitlines():
                try:
                    log.events.append(json.loads(ln))
                except ValueError:
                    continue
        except OSError:
            pass
        return log

    # ---- aggregates -------------------------------------------------------------------
    def demand_priorities(self, min_count: int = 1) -> list[dict[str, object]]:
        """Unmet demand, most requested first. Letitia uses this to prioritise recruitment."""
        c: Counter[tuple[str, str, str]] = Counter()
        days: dict[tuple[str, str, str], list[str]] = {}
        for e in self.events:
            if e["type"] == "demand":
                k = (str(e["category"]), str(e.get("region", "unspecified")), str(e["reason"]))
                c[k] += 1
                days.setdefault(k, []).append(str(e["day"]))
        rows = [{"category": k[0], "region": k[1], "reason": k[2], "count": n,
                 "first_day": min(days[k]), "last_day": max(days[k])}
                for k, n in c.items() if n >= min_count]
        return sorted(rows, key=lambda r: (-int(r["count"]), str(r["category"])))  # type: ignore[call-overload]

    def feedback_summary(self) -> dict[str, object]:
        fb = [e for e in self.events if e["type"] == "feedback"]
        helpful = sum(1 for e in fb if e["helpful"])
        reasons = Counter(str(e["reason"]) for e in fb if not e["helpful"])
        return {"total": len(fb), "helpful": helpful, "not_helpful": len(fb) - helpful,
                "helpful_rate": round(helpful / len(fb), 3) if fb else None,
                "top_problems": reasons.most_common(5)}

    def recommendation_summary(self) -> dict[str, object]:
        rec = [e for e in self.events if e["type"] == "recommendation"]
        zero = sum(1 for e in rec if e["n_results"] == 0)
        return {"total": len(rec), "zero_result_rate": round(zero / len(rec), 3) if rec else None,
                "clarified": sum(1 for e in rec if e.get("clarified")),
                "avg_results": round(sum(int(e["n_results"]) for e in rec) / len(rec), 2)  # type: ignore[call-overload]
                if rec else None}

    def requirements_summary(self) -> dict[str, object]:
        req = [e for e in self.events if e["type"] == "requirement"]
        def dist(key: str) -> list[tuple[str, int]]:
            return Counter(str(e[key]) for e in req if e.get(key) != "unstated").most_common(6)
        return {"total": len(req), "org_size": dist("org_size"), "budget_band": dist("budget_band"),
                "goal_band": dist("goal_band"), "urgent": sum(1 for e in req if e.get("urgent")),
                "services": Counter(str(e["category"]) for e in req).most_common(10)}

    def counts(self, type_: str) -> int:
        return sum(1 for e in self.events if e["type"] == type_)
