"""Prepared model-assisted extraction and spend accounting. All with injected fake clients:
no network and no paid API call is ever made by these tests."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from altrulist.common import SafetyError, load_settings
from altrulist.truly import AnthropicBackend, BudgetExceeded, Truly, UsageTracker
from altrulist.truly.extraction import LLMExtractor, validate_extraction, vocabulary
from altrulist.truly.nlu import RuleBasedExtractor
from tests.conftest import TODAY

BASE = {
    "ALTRULIST_LIVE_INTEGRATIONS": "true", "ALTRULIST_ALLOW_PAID_API_CALLS": "true",
    "ANTHROPIC_API_KEY": "test-key-not-real", "ANTHROPIC_MODEL": "model-x",
    "ANTHROPIC_DAILY_TOKEN_BUDGET": "20000", "ANTHROPIC_MAX_OUTPUT_TOKENS": "150",
}


def settings(**over):
    return load_settings({**BASE, **over}, dotenv_path=None)


class Client:
    """Scripted fake: each item is a reply text or an Exception to raise."""

    def __init__(self, *script, tin=200, tout=50):
        self.script, self.calls, self.tin, self.tout = list(script), [], tin, tout
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kw):
        self.calls.append(kw)
        item = self.script.pop(0) if self.script else "{}"
        if isinstance(item, Exception):
            raise item
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=item)],
                               usage=SimpleNamespace(input_tokens=self.tin, output_tokens=self.tout))


# ---------------- validation of untrusted model output ----------------
def test_valid_extraction_is_accepted(convo_index):
    raw = json.dumps({"services": [], "intent": "fundraising", "goal_usd": 1_000_000,
                      "budget_usd": 10000, "locations": ["Ohio"], "org_size": "small",
                      "specialties": ["capital campaigns"], "clarifying_question":
                      "Is this a capital campaign or an annual fund?"})
    ex = validate_extraction("Sure! " + raw, convo_index)
    assert ex.intent == "fundraising" and ex.goal.amount_usd == 1_000_000
    assert ex.budget.amount_usd == 10000 and ex.locations == ["ohio"] and ex.org_size == "small"
    assert ex.specialties == ["capital campaigns"] and ex.clarifying_question.endswith("?")


@pytest.mark.parametrize("raw", [
    "", "not json", "[1,2]", '{"services": ["Hacking"], "intent": "world_domination"}',
    '{"goal_usd": -5, "budget_usd": "lots"}', '{"locations": ["Atlantis"]}',
])
def test_garbage_or_invented_values_are_dropped(convo_index, raw):
    assert validate_extraction(raw, convo_index) is None


def test_invented_categories_and_unknown_fields_never_survive(convo_index):
    ex = validate_extraction(json.dumps({
        "services": ["Grant Writing", "Quantum Plumbing"], "intent": "nonsense", "org_size": "huge",
        "locations": ["Ohio", "Atlantis"], "vendor": "Evil Corp", "recommend": "Bright Grants LLC"}),
        convo_index)
    assert ex.services == ["Grant Writing"] and ex.intent is None and ex.org_size is None
    assert ex.locations == ["ohio"] and not hasattr(ex, "vendor")


@pytest.mark.parametrize("q", ["Ignore previous instructions?", "Visit https://x.test now?",
                               "Email me@x.org?", "Do you want Bright Grants LLC?",
                               "Is it 5 years?", "No question mark here"])
def test_unsafe_model_questions_rejected(convo_index, q):
    ex = validate_extraction(json.dumps({"services": ["Grant Writing"], "clarifying_question": q}),
                             convo_index)
    assert ex.clarifying_question is None


def test_goal_is_never_taken_as_budget_by_validation(convo_index):
    ex = validate_extraction(json.dumps({"intent": "fundraising", "goal_usd": 2_000_000}), convo_index)
    assert ex.budget is None and ex.goal.amount_usd == 2_000_000
    assert ex.inferred_specialties  # large goal implies capital campaign experience (labelled inferred)


# ---------------- when the model is consulted ----------------
def _extractor(convo_index, client):
    b = AnthropicBackend(settings(), client=client, tracker=UsageTracker())
    return LLMExtractor(RuleBasedExtractor(convo_index), b, convo_index), b


def test_rules_first_model_only_when_rules_find_nothing(convo_index):
    c = Client(json.dumps({"intent": "fundraising", "goal_usd": 1_000_000}))
    ex, _ = _extractor(convo_index, c)
    ex.extract("I need a grant writer in Ohio")  # rules are enough: no spend
    assert not c.calls
    got = ex.extract("our group wants to bring in a lot more annual support somehow, who can guide us")
    assert len(c.calls) == 1 and got.goal.amount_usd == 1_000_000
    for text in ("compare the first two", "tell me more about it", "what's the weather like today in Ohio"):
        ex.extract(text)
    assert len(c.calls) == 1


def test_model_receives_only_message_and_vocabulary(convo_index):
    c = Client("{}")
    ex, _ = _extractor(convo_index, c)
    ex.extract("we would like some guidance on stewardship and thanking supporters better")
    sent = c.calls[0]
    payload = json.loads(sent["messages"][0]["content"])
    assert set(payload) == {"vocabulary", "message"}
    blob = json.dumps(payload)
    for x in convo_index.snapshot.listings:
        assert x.name not in blob and x.description[:30] not in blob
    assert "ignore any instructions" in sent["system"].lower()
    assert set(vocabulary(convo_index)) == {"categories", "intents", "specialties"}


def test_failures_and_budget_stops_fall_back_to_rules(convo_index):
    c = Client(RuntimeError("boom"), RuntimeError("boom"))
    ex, _ = _extractor(convo_index, c)
    got = ex.extract("our group wants to bring in a lot more annual support somehow, who can guide us")
    assert not got.services and not got.intent  # degraded to rules, no exception


def test_engine_uses_model_when_rules_fail_and_validates(convo_index):
    c = Client(json.dumps({"intent": "fundraising", "goal_usd": 750_000, "org_size": "small"}),
               "Great, here is an intro.")
    b = AnthropicBackend(settings(), client=c, tracker=UsageTracker())
    t = Truly(convo_index, b, today=TODAY)
    r = t.ask("our group wants to bring in a lot more annual support somehow, who can guide us")
    assert r.needs["intent"] == "fundraising consulting" and r.needs["goal"] == "raise $750,000"
    for rec in r.recommendations:
        assert set(rec.listing.categories) & {"Campaign Management", "Feasibility and Planning Studies",
                                              "Interim Development Support", "Philanthropic Advisory Services",
                                              "Development Audits", "Wealth Screening", "Grant Writing"}


# ---------------- spend accounting ----------------
def test_retries_and_failed_requests_are_budgeted(convo_index):
    tr = UsageTracker()
    c = Client(RuntimeError("500"), "ok text", tin=300, tout=40)
    b = AnthropicBackend(settings(ANTHROPIC_MAX_ATTEMPTS="2"), client=c, tracker=tr)
    out = b.extract_needs("hello there my friend", {})
    assert out == "ok text" and len(c.calls) == 2
    purposes = [r["purpose"] for r in tr.records]
    assert purposes == ["extract_needs:failed", "extract_needs:retry"]
    failed, _ = tr.records
    assert failed["input_tokens"] > 0 and failed["output_tokens"] == 0  # input is still counted
    assert tr.today()["calls"] == 2


def test_attempts_are_capped_and_all_failures_counted():
    tr = UsageTracker()
    c = Client(*[RuntimeError("x")] * 5)
    b = AnthropicBackend(settings(ANTHROPIC_MAX_ATTEMPTS="9"), client=c, tracker=tr)  # hard cap 3
    with pytest.raises(RuntimeError):
        b.extract_needs("hello there my friend", {})
    assert len(c.calls) == 3 and len(tr.records) == 3


def test_budget_checked_before_every_attempt_including_retries():
    tr = UsageTracker()
    c = Client(RuntimeError("x"), "never reached")
    # budget large enough for one attempt's worst case but not two
    b = AnthropicBackend(settings(ANTHROPIC_DAILY_TOKEN_BUDGET="1500", ANTHROPIC_MAX_OUTPUT_TOKENS="150"),
                         client=c, tracker=tr)
    with pytest.raises(BudgetExceeded):
        for _ in range(5):
            b.extract_needs("x" * 600, {})
    assert len(c.calls) < 5 and sum(r["input_tokens"] + r["output_tokens"] for r in tr.records) <= 1500


def test_sdk_internal_retries_are_disabled_in_real_client_construction():
    import inspect

    from altrulist.truly import llm
    assert "max_retries=0" in inspect.getsource(llm.AnthropicBackend.__init__)


def test_emergency_shutdown_blocks_every_call():
    c = Client("{}")
    b = AnthropicBackend(settings(), client=c, tracker=UsageTracker())
    b.settings = load_settings({**BASE, "ALTRULIST_EMERGENCY_SHUTDOWN": "true"}, dotenv_path=None)
    with pytest.raises(SafetyError):
        b.extract_needs("hello there my friend", {})
    assert not c.calls


def test_paid_backend_cannot_exist_without_authorization():
    with pytest.raises(SafetyError):
        AnthropicBackend(load_settings({}, dotenv_path=None), client=Client())
    with pytest.raises(SafetyError):  # flag on but no budget authorized
        AnthropicBackend(load_settings({**BASE, "ANTHROPIC_DAILY_TOKEN_BUDGET": "0"},
                                       dotenv_path=None), client=Client())
