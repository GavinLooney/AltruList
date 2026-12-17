import json
from types import SimpleNamespace

import pytest

from altrulist.common import SafetyError, load_settings
from altrulist.truly import (
    AnthropicBackend,
    BudgetExceeded,
    BudgetGuard,
    IntroContext,
    MockLLM,
    Truly,
    UsageTracker,
)
from altrulist.truly.grounding import audit_reply, validate_intro
from altrulist.truly.llm import SYSTEM_PROMPT, template_intro
from tests.conftest import TODAY

BASE = {
    "ALTRULIST_LIVE_INTEGRATIONS": "true", "ALTRULIST_ALLOW_PAID_API_CALLS": "true",
    "ANTHROPIC_API_KEY": "test-key-not-real", "ANTHROPIC_MODEL": "model-x",
    "ANTHROPIC_DAILY_TOKEN_BUDGET": "5000", "ANTHROPIC_MAX_OUTPUT_TOKENS": "120",
}
CTX = IntroContext("find", {"services": ["Grant Writing"], "locations": ["Ohio"]}, 2,
                   ("Grant Writing",), (), "I need a grant writer in Ohio")


class FakeClient:
    def __init__(self, text="Here are some options that look like a good place to start.",
                 tin=300, tout=40):
        self.calls = []
        self.text, self.tin, self.tout = text, tin, tout
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kw):
        self.calls.append(kw)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=self.text)],
                               usage=SimpleNamespace(input_tokens=self.tin,
                                                     output_tokens=self.tout))


def settings(**over):
    return load_settings({**BASE, **over}, dotenv_path=None)


# ---------------- gates ----------------
def test_default_settings_cannot_construct_backend():
    with pytest.raises(SafetyError):
        AnthropicBackend(load_settings({}, dotenv_path=None), client=FakeClient())


def test_each_requirement_is_enforced():
    for over, _ in (({"ANTHROPIC_API_KEY": ""}, "key"), ({"ANTHROPIC_MODEL": ""}, "model"),
                    ({"ALTRULIST_ALLOW_PAID_API_CALLS": "false"}, "flag"),
                    ({"ALTRULIST_EMERGENCY_SHUTDOWN": "true"}, "shutdown"),
                    ({"ANTHROPIC_DAILY_TOKEN_BUDGET": "0"}, "no budget")):
        with pytest.raises(SafetyError):
            AnthropicBackend(settings(**over), client=FakeClient())


def test_usd_budget_needs_prices():
    s = settings(ANTHROPIC_DAILY_TOKEN_BUDGET="0", ANTHROPIC_DAILY_USD_BUDGET="1")
    with pytest.raises(BudgetExceeded, match="prices"):  # refused at construction
        AnthropicBackend(s, client=FakeClient(), tracker=UsageTracker())


def test_request_shape_limits_and_no_vendor_data():
    c = FakeClient()
    b = AnthropicBackend(settings(), client=c, tracker=UsageTracker())
    assert b.write_intro(CTX).startswith("Here are")
    kw = c.calls[0]
    assert kw["model"] == "model-x" and kw["max_tokens"] == 120 and kw["system"] == SYSTEM_PROMPT
    payload = json.loads(kw["messages"][0]["content"])
    assert set(payload) == {"task", "understood_needs", "has_results", "clarifying_options",
                            "user_message"}


def test_usage_is_tracked_and_budget_enforced():
    tr = UsageTracker()
    b = AnthropicBackend(settings(ANTHROPIC_DAILY_TOKEN_BUDGET="1000",
                                  ANTHROPIC_PRICE_INPUT_PER_MTOK_USD="1",
                                  ANTHROPIC_PRICE_OUTPUT_PER_MTOK_USD="5"),
                         client=FakeClient(tin=400, tout=50), tracker=tr)
    b.write_intro(CTX)
    t = tr.today()
    assert t["calls"] == 1 and t["input_tokens"] == 400 and t["output_tokens"] == 50
    assert t["est_cost_usd"] == pytest.approx((400 * 1 + 50 * 5) / 1e6)
    b.write_intro(CTX)
    with pytest.raises(BudgetExceeded, match="token budget"):
        b.write_intro(CTX)  # 900 used + reservation would exceed 1000


def test_usd_budget_blocks_before_spending():
    s = settings(ANTHROPIC_DAILY_TOKEN_BUDGET="0", ANTHROPIC_DAILY_USD_BUDGET="0.0001",
                 ANTHROPIC_PRICE_INPUT_PER_MTOK_USD="10", ANTHROPIC_PRICE_OUTPUT_PER_MTOK_USD="50")
    c = FakeClient()
    b = AnthropicBackend(s, client=c, tracker=UsageTracker())
    with pytest.raises(BudgetExceeded):
        b.write_intro(CTX)
    assert c.calls == []  # blocked before any request


def test_usage_log_has_no_content(tmp_path):
    tr = UsageTracker(tmp_path / "u.jsonl")
    AnthropicBackend(settings(), client=FakeClient(), tracker=tr).write_intro(CTX)
    row = (tmp_path / "u.jsonl").read_text(encoding="utf-8")
    assert "grant writer" not in row and "model-x" in row and "purpose" in row


def test_guard_standalone_counts_across_days(monkeypatch):
    now = [0.0]
    tr = UsageTracker(clock=lambda: now[0])
    tr.record("m", 600, 300, 0.0, "x")
    g = BudgetGuard(settings(ANTHROPIC_DAILY_TOKEN_BUDGET="1000"), tr)
    with pytest.raises(BudgetExceeded):
        g.check(100, 100)
    now[0] += 86_400  # next UTC day: usage resets
    g.check(100, 100)


# ---------------- engine integration with a (fake) paid model ----------------
def test_engine_uses_valid_model_intro_and_counts_calls(convo_index):
    tr = UsageTracker()
    b = AnthropicBackend(settings(), client=FakeClient(), tracker=tr)
    t = Truly(convo_index, b, today=TODAY, max_llm_calls_per_session=2)
    sid = t.start_session()
    r = t.handle(sid, "grant writer in Ohio")
    assert r.llm_used and r.text.startswith("Here are some options")
    t.handle(sid, "compare the first two")
    r3 = t.handle(sid, "grant writer in Michigan")  # per-session cap (2) reached -> template
    assert not r3.llm_used and tr.today()["calls"] == 2


@pytest.mark.parametrize("bad", [
    "Bright Grants LLC is the best choice and guaranteed to win.",
    "Try Acme Fundraising Wizards.",  # unknown name: no digits/claims, still allowed generic text
    "They have 20 years of experience.",
    "Visit https://evil.test for more.",
    "Email me at x@y.org",
    "Hope Haven Consulting is certified.",
    "Great reviews and ratings everywhere!",
])
def test_bad_model_text_is_replaced_by_template(convo_index, bad):
    t = Truly(convo_index, AnthropicBackend(settings(), client=FakeClient(bad),
                                            tracker=UsageTracker()), today=TODAY)
    r = t.ask("grant writer in Ohio")
    assert r.kind == "find"
    if "Acme" not in bad:  # generic text without claims is acceptable
        assert bad not in r.text
    assert "evil.test" not in r.text and "x@y.org" not in r.text
    assert "guaranteed" not in r.text.lower() and "certified" not in r.text.lower()


def test_backend_errors_degrade_to_template(convo_index):
    class Boom:
        paid = True

        def write_intro(self, ctx):
            raise RuntimeError("network down")
    r = Truly(convo_index, Boom(), today=TODAY).ask("grant writer in Ohio")
    assert r.kind == "find" and r.text.startswith("I found")


def test_budget_exception_degrades_to_template(convo_index):
    s = settings(ANTHROPIC_DAILY_TOKEN_BUDGET="10")
    b = AnthropicBackend(s, client=FakeClient(), tracker=UsageTracker())
    r = Truly(convo_index, b, today=TODAY).ask("grant writer in Ohio")
    assert r.kind == "find" and not r.llm_used


# ---------------- grounding helpers ----------------
def test_validate_intro_rules(convo_snapshot):
    names = [x.name for x in convo_snapshot.listings]
    assert validate_intro("Happy to help you find a good starting point.", names)
    for bad in ("", "x" * 500, "We found 3 options", "See www.x.com", "Contact a@b.co",
                "Call 555-123-4567", "**bold**", "Hope Haven Consulting looks right",
                "These are the best", "One. Two. Three. Four."):
        assert validate_intro(bad, names) is None, bad


def test_audit_catches_unexpected_urls_and_names():
    ok = audit_reply("See https://a.test/x", intro="Hi.", allowed_urls={"https://a.test/x"},
                     shown_names=[], all_names=["Foo Bar Inc"])
    assert ok == []
    bad = audit_reply("See https://evil.test and a@b.co", intro="Try Foo Bar Inc.",
                      allowed_urls=set(), shown_names=[], all_names=["Foo Bar Inc"])
    assert len(bad) == 3


def test_mock_intro_passes_validation_for_every_kind(convo_snapshot):
    names = [x.name for x in convo_snapshot.listings]
    for kind in ("find", "clarify", "compare", "detail"):
        ctx = IntroContext(kind, {}, 2)
        assert validate_intro(MockLLM().write_intro(ctx), names), kind
        assert template_intro(ctx)


# ---- spending history survives restarts; lifetime ceiling -----------------------------------------
def test_usage_history_survives_restart_and_lifetime_cap_blocks(tmp_path):
    from altrulist.common import load_settings
    from altrulist.truly.llm import BudgetExceeded, BudgetGuard, UsageTracker
    log = tmp_path / "u.jsonl"
    s = load_settings({"ANTHROPIC_DAILY_USD_BUDGET": "5", "ANTHROPIC_DAILY_TOKEN_BUDGET": "10000000",
                       "ANTHROPIC_PRICE_INPUT_PER_MTOK_USD": "1", "ANTHROPIC_PRICE_OUTPUT_PER_MTOK_USD": "1",
                       "ANTHROPIC_LIFETIME_USD_CAP": "0.25"})
    t1 = UsageTracker(log)
    t1.record("m", 1000, 100, 0.24, "test")
    t2 = UsageTracker(log)  # "restart": a fresh process must see what was already spent
    assert t2.lifetime_usd() == 0.24 and t2.today()["est_cost_usd"] == 0.24
    g = BudgetGuard(s, t2)
    g.check(10, 10)  # small call still fits under the 0.25 ceiling
    with pytest.raises(BudgetExceeded):
        g.check(900_000, 100_000)  # would pass the daily budget but not the lifetime ceiling
    t2.record("m", 1, 1, 0.02, "test")
    with pytest.raises(BudgetExceeded):
        BudgetGuard(s, UsageTracker(log)).check(100_000, 100_000)


def test_research_budget_history_survives_restart(tmp_path):
    from altrulist.research.budget import ResearchBudget, ResearchLimits
    log = tmp_path / "r.jsonl"
    b1 = ResearchBudget(ResearchLimits(), log_path=log)
    b1.record("search", "c1", 0.011)
    b2 = ResearchBudget(ResearchLimits(), log_path=log)
    assert round(b2.spend("day"), 3) == 0.011
