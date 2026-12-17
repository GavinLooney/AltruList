"""AI-driven tool selection for Truly.

The model decides WHICH tool should handle a message (answer, search, research, contact info,
compatibility, comparison, RFP, clarify). It never produces vendor facts: its output is a strict,
closed-schema decision that is validated here and then dispatched to the existing deterministic
handlers, which render every fact from the directory or from cited research. Any invalid, unsafe,
over-budget or failed decision returns None and the rule-based router handles the message.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from .grounding import _EMAIL, _MARKUP, _PHONE, _URL, CLAIM_WORDS, _names_in, validate_intro

ACTIONS = ("answer_directly", "search_directory", "research_official_site", "research_independent",
           "contact_info", "compatibility", "compare", "rfp", "clarify")
COMPANY_ACTIONS = {"research_official_site", "research_independent", "contact_info", "compatibility"}
# action -> follow-up kind understood by the deterministic follow-up layer
FOLLOWUP_KIND = {"research_official_site": "research_company", "research_independent": "credibility",
                 "contact_info": "contact", "compatibility": "compat"}
COMPOSE_ACTIONS = {"compare", "compatibility", "research_official_site", "research_independent"}
MAX_ANSWER_CHARS = 700
MAX_QUESTION_CHARS = 200
MAX_REFS = 5


@dataclass
class Decision:
    action: str
    ids: list[int] = field(default_factory=list)
    guidance_topic: str | None = None
    answer: str | None = None
    question: str | None = None


def build_context(*, needs_text: str, stage: str, companies: list[tuple[int, str]],
                  topics: Iterable[str], research_on: bool, search_on: bool, rfp_active: bool) -> dict[str, object]:
    """Compact, trusted context. Companies are numbered refs (1..n); ids never reach the model."""
    actions = [a for a in ACTIONS if not (a == "research_independent" and not search_on)
               and not (a == "research_official_site" and not research_on)]
    return {"actions": actions, "needs": needs_text[:300], "stage": stage,
            "companies": [{"ref": i, "name": n[:80]} for i, (_, n) in enumerate(companies, 1)],
            "guidance_topics": list(topics), "research_enabled": research_on,
            "independent_search_enabled": search_on, "rfp_in_progress": rfp_active}


def _valid_answer(text: object, names: Iterable[str]) -> str | None:
    t = " ".join(str(text or "").split())
    if not t or len(t) > MAX_ANSWER_CHARS:
        return None
    if _URL.search(t) or _EMAIL.search(t) or _PHONE.search(t) or _MARKUP.search(t):
        return None
    if CLAIM_WORDS.search(t) or re.search(r"[$%]|\b\d{3,}\b", t):  # no prices, statistics or vendor-style claims
        return None
    if len(re.findall(r"[.!?](?:\s|$)", t)) > 5 or _names_in(t, names, min_len=3):
        return None
    return t


def _valid_question(text: object, names: Iterable[str]) -> str | None:
    t = validate_intro(str(text or ""), names)
    if not t or len(t) > MAX_QUESTION_CHARS or not t.endswith("?"):
        return None
    return t


def parse(raw: str, *, companies: list[tuple[int, str]], topics: Iterable[str], names: Iterable[str],
          allowed_actions: Iterable[str]) -> Decision | None:
    """Strictly validate the model output. Returns None for anything unexpected."""
    m = re.search(r"\{.*\}", raw or "", re.DOTALL)
    if not m or len(raw) > 4000:
        return None
    try:
        obj = json.loads(m.group(0))
    except ValueError:
        return None
    if not isinstance(obj, dict) or set(obj) - {"action", "companies", "guidance_topic", "answer", "question"}:
        return None
    action = obj.get("action")
    if not isinstance(action, str) or action not in set(allowed_actions) or action not in ACTIONS:
        return None
    refs = obj.get("companies") or []
    if not isinstance(refs, list) or len(refs) > MAX_REFS:
        return None
    ids: list[int] = []
    for r in refs:
        if isinstance(r, bool) or not isinstance(r, int) or not 1 <= r <= len(companies):
            return None  # a hallucinated reference invalidates the whole decision
        if companies[r - 1][0] not in ids:
            ids.append(companies[r - 1][0])
    d = Decision(action, ids)
    if action == "compare" and len(ids) == 1:
        return None
    if action == "answer_directly":
        topic = obj.get("guidance_topic")
        known = list(topics)
        if topic is not None:
            if not isinstance(topic, str) or topic not in known:
                return None
            d.guidance_topic = topic
        else:
            d.answer = _valid_answer(obj.get("answer"), names)
            if d.answer is None:
                return None
    elif action == "clarify":
        d.question = _valid_question(obj.get("question"), names)
        if d.question is None:
            return None
    return d


# ---- grounded composition ---------------------------------------------------------------------
MAX_COMPOSED_CHARS = 800
_NUMBERISH = re.compile(r"[$]?\d[\d,.]*%?")
_WORD = re.compile(r"[A-Za-z][A-Za-z'-]+")
_ABSOLUTES = re.compile(r"\b(guarantee[sd]?|definitely will|certainly will|always|never fails|no risk|"
                        r"best in|number one|#1)\b", re.IGNORECASE)


def validate_composed(text: object, *, sheet: str, user_message: str, names: Iterable[str],
                      shown_names: Iterable[str]) -> str | None:
    """Accept a model-written, personalized answer ONLY if it adds nothing the fact sheet lacks:
    no new numbers, links, contacts, markup, absolutes, claim words, or company names beyond the
    ones the sheet already presents."""
    t = " ".join(str(text or "").split())
    if not t or len(t) > MAX_COMPOSED_CHARS:
        return None
    if _URL.search(t) or _EMAIL.search(t) or _PHONE.search(t) or _MARKUP.search(t) or _ABSOLUTES.search(t):
        return None
    if len(re.findall(r"[.!?](?:\s|$)", t)) > 6:
        return None
    base = (sheet + " " + user_message).lower()
    for n in _NUMBERISH.findall(t):
        if n.strip(".,").lower() not in base:
            return None  # a figure that isn't in the verified facts or the customer's own words
    for m in CLAIM_WORDS.finditer(t):
        if m.group(0).lower() not in base:
            return None  # praise or credentials the facts don't contain
    allowed = {n.lower() for n in shown_names}
    for n in _names_in(t, names, min_len=3):
        if n.lower() not in allowed:
            return None  # a company the reply doesn't present
    return t
