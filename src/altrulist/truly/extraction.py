"""Model-assisted intent extraction (PREPARED, inert unless a paid backend is enabled).

The model sees only the customer's PII-redacted message plus a fixed vocabulary, and must answer
with JSON. Whatever it returns is untrusted: every field is validated against the directory's
own vocabulary, and anything unknown is dropped. The rule-based extractor runs first, and the
model is consulted only when the rules found no service at all (saving cost and risk).
"""

from __future__ import annotations

import json
import re

from altrulist.directory import DirectoryIndex

from .llm import BudgetExceeded
from .needs import Budget, Goal
from .nlu import (
    _COMPARE,
    _DETAIL,
    _EXPLAIN,
    _HELP_VERBS,
    _OFFTOPIC,
    _REFINE,
    Extracted,
    RuleBasedExtractor,
)
from .taxonomy import FAMILIES, infer_specialties

MAX_QUESTION_CHARS = 200
_SIZES = {"small", "medium", "large"}
_BAD_QUESTION = re.compile(r"https?://|www\.|@|\d|<|>|`|\{|\}|\bignore\b|\bsystem\b", re.IGNORECASE)


def vocabulary(index: DirectoryIndex) -> dict[str, object]:
    specs = sorted({s for f in FAMILIES.values() for s in f.specialties})
    return {"categories": sorted(index.category_counts), "intents": sorted(FAMILIES),
            "specialties": specs}


def _int(v: object, lo: int, hi: int) -> int | None:
    if isinstance(v, bool) or not isinstance(v, int | float):
        return None
    return int(v) if lo <= v <= hi else None


def validate_extraction(raw: str, index: DirectoryIndex) -> Extracted | None:
    """Parse and sanitise model output. Returns None unless something usable survives."""
    m = re.search(r"\{.*\}", raw or "", re.DOTALL)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    cats = set(index.category_counts)
    ex = Extracted()
    svcs = data.get("services")
    if isinstance(svcs, list):
        ex.services = [s for s in dict.fromkeys(svcs) if isinstance(s, str) and s in cats][:3]
    intent = data.get("intent")
    if isinstance(intent, str) and intent in FAMILIES and not ex.services:
        ex.intent = intent
    spec = data.get("specialties")
    if ex.intent and isinstance(spec, list):
        allowed = set(FAMILIES[ex.intent].specialties)
        ex.specialties = [s for s in dict.fromkeys(spec) if isinstance(s, str) and s in allowed]
    goal = _int(data.get("goal_usd"), 100, 50_000_000_000)
    if goal:
        ex.goal = Goal("raise_funds", goal)
    budget = _int(data.get("budget_usd"), 50, 50_000_000)
    if budget:
        ex.budget = Budget("amount", budget)
    locs = data.get("locations")
    if isinstance(locs, list):
        found, _ = index.extract_locations(" in ".join(str(x)[:60] for x in locs[:4]
                                                        if isinstance(x, str)))
        ex.locations = found  # only places the directory recognises survive
    if data.get("org_size") in _SIZES:
        ex.org_size = data["org_size"]
    q = data.get("clarifying_question")
    if isinstance(q, str) and 5 <= len(q) <= MAX_QUESTION_CHARS and q.strip().endswith("?") \
            and not _BAD_QUESTION.search(q) and not any(
                x.name.lower() in q.lower() for x in index.snapshot.listings):
        ex.clarifying_question = q.strip()
    if ex.intent and ex.goal:
        ex.inferred_specialties = [x for x in infer_specialties(FAMILIES[ex.intent], ex.goal.amount_usd)
                                   if x not in ex.specialties]
    usable = (ex.services or ex.intent or ex.goal or ex.budget or ex.locations or ex.org_size
              or ex.clarifying_question)
    return ex if usable else None


class LLMExtractor:
    """Rules first; the model only when the rules found no service. Failures fall back silently."""

    def __init__(self, rules: RuleBasedExtractor, backend: object, index: DirectoryIndex) -> None:
        self.rules, self.backend, self.index = rules, backend, index
        self.model_calls = 0

    def extract(self, text: str, allow_ambiguous: bool = True) -> Extracted:
        ex = self.rules.extract(text, allow_ambiguous)
        if ex.services or ex.intent or ex.ambiguous or len(text.split()) < 4:
            return ex
        if (_COMPARE.search(text) or _DETAIL.search(text) or _EXPLAIN.search(text)
                or _REFINE.search(text) or _OFFTOPIC.search(text)
                or not (_HELP_VERBS.search(text) or len(text.split()) >= 8)):
            return ex  # not a new service request: don't spend a model call on it
        try:
            raw = self.backend.extract_needs(text, vocabulary(self.index))  # type: ignore[attr-defined]
            self.model_calls += 1
        except (BudgetExceeded, RuntimeError, OSError):
            return ex
        except Exception:  # noqa: BLE001 - safety gates, SDK errors: degrade to rules
            return ex
        got = validate_extraction(raw, self.index)
        if got is None:
            return ex
        # keep what the rules found (budget, places...), add what the model understood
        ex.services = got.services or ex.services
        ex.intent = got.intent
        ex.specialties = got.specialties
        ex.inferred_specialties = got.inferred_specialties
        ex.goal = ex.goal or got.goal
        ex.budget = ex.budget or got.budget
        ex.locations = ex.locations or got.locations
        ex.org_size = ex.org_size or got.org_size
        ex.clarifying_question = got.clarifying_question
        if ex.services or ex.intent:
            ex.keywords = []  # the model resolved what the loose words meant
        return ex
