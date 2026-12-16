import pytest

from altrulist.admin import AgentRegistry, system_status
from altrulist.common import (
    SafetyError,
    load_settings,
    require_email_sending,
    require_live,
    require_paid_api,
)
from altrulist.letitia import (
    Prospect,
    ProspectStatus,
    ProspectType,
    SuppressionList,
    approve,
    check_can_send,
)
from altrulist.stripe_integration import ANNUAL, MONTHLY, MockBillingClient
from altrulist.truly import MockLLM, Truly
from altrulist.wordpress import Listing, MockDirectoryClient

LISTINGS = [
    Listing("1", "Example Web Co", "Web Design", "Ohio", "Websites for nonprofits", "https://x/1"),
    Listing("2", "Sample Legal LLC", "Legal", "Texas", "Nonprofit legal help", "https://x/2"),
]


def test_defaults_are_safe():
    s = load_settings({})
    assert not (s.live_integrations or s.allow_paid_api_calls or s.outbound_email_enabled)
    assert s.daily_email_limit == 0 and not s.is_production


def test_secrets_not_in_repr():
    s = load_settings({"ANTHROPIC_API_KEY": "sk-secret", "STRIPE_SECRET_KEY": "sk_x"})
    assert "sk-secret" not in repr(s) and "sk_x" not in repr(s)


def test_gates_block_by_default():
    s = load_settings({})
    for gate in (require_live, require_paid_api, require_email_sending):
        with pytest.raises(SafetyError):
            gate(s)


def test_emergency_shutdown_overrides():
    s = load_settings({
        "ALTRULIST_LIVE_INTEGRATIONS": "true",
        "ALTRULIST_EMERGENCY_SHUTDOWN": "true",
    })
    with pytest.raises(SafetyError):
        require_live(s)


def test_email_limit_enforced():
    s = load_settings({"ALTRULIST_OUTBOUND_EMAIL_ENABLED": "1", "ALTRULIST_DAILY_EMAIL_LIMIT": "2"})
    require_email_sending(s, 1)
    with pytest.raises(SafetyError):
        require_email_sending(s, 2)


def test_pricing():
    assert MONTHLY.price_cents == 500
    assert ANNUAL.price_cents == 5000 and ANNUAL.compare_at_cents == 6000
    assert ANNUAL.savings_cents == 1000 and ANNUAL.savings_percent == 17


def test_mock_checkout_rejects_unknown_plan():
    assert MockBillingClient().create_checkout_session("annual", "a@b.c").startswith("mock://")
    with pytest.raises(ValueError):
        MockBillingClient().create_checkout_session("bogus", "a@b.c")


def test_truly_only_recommends_directory_listings():
    t = Truly(MockDirectoryClient(LISTINGS), MockLLM())
    r = t.ask("legal help")
    assert [i.name for i in r.listings] == ["Sample Legal LLC"]
    assert "Sample Legal LLC" in r.text and len(t.history) == 2
    assert "couldn't find" in Truly(MockDirectoryClient([]), MockLLM()).ask("zzz").text


SEND_ENV = {
    "ALTRULIST_OUTBOUND_EMAIL_ENABLED": "true",
    "ALTRULIST_DAILY_EMAIL_LIMIT": "5",
    "OUTREACH_SENDER_NAME": "Test Sender",
    "OUTREACH_SENDER_EMAIL": "sender@example.test",
    "OUTREACH_SENDER_SIGNATURE": "-- Test Sender",
}


def _prospect(**kw):
    return Prospect("Lead@Example.org", "Example Org", sources=["https://example.org/about"], **kw)


def test_letitia_send_requires_everything():
    s = load_settings(SEND_ENV)
    sup = SuppressionList()
    p = _prospect()
    with pytest.raises(SafetyError, match="approval"):
        check_can_send(s, p, sup)
    approve(p, "chris")
    check_can_send(s, p, sup)
    sup.add("lead@example.org")
    with pytest.raises(SafetyError, match="suppressed"):
        check_can_send(s, p, sup)


def test_letitia_blocked_when_email_disabled():
    p = _prospect()
    approve(p, "chris")
    with pytest.raises(SafetyError):
        check_can_send(load_settings({}), p, SuppressionList())


def test_letitia_requires_configured_sender_identity():
    env = {k: v for k, v in SEND_ENV.items() if k != "OUTREACH_SENDER_EMAIL"}
    p = _prospect()
    approve(p, "chris")
    with pytest.raises(SafetyError, match="sender"):
        check_can_send(load_settings(env), p, SuppressionList())


def test_letitia_blocks_duplicates_and_unsourced_prospects():
    p = _prospect(prospect_type=ProspectType.NONPROFIT)
    approve(p, "chris")
    p.status = ProspectStatus.CONTACTED
    with pytest.raises(SafetyError, match="already contacted"):
        check_can_send(load_settings(SEND_ENV), p, SuppressionList())
    with pytest.raises(ValueError, match="source"):
        approve(Prospect("x@y.org", "Y"), "chris")


def test_dotenv_loaded_and_environment_wins(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text('# c\nALTRULIST_ENV=staging\nANTHROPIC_MODEL="m-1"\nexport STRIPE_SECRET_KEY=k\n')
    monkeypatch.delenv("ALTRULIST_ENV", raising=False)
    monkeypatch.setenv("ANTHROPIC_MODEL", "from-real-env")
    s = load_settings(dotenv_path=f)
    assert s.env == "staging" and s.stripe_secret_key == "k"
    assert s.anthropic_model == "from-real-env"


def test_dotenv_ignored_in_production(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text("ALTRULIST_LIVE_INTEGRATIONS=true\n")
    monkeypatch.setenv("ALTRULIST_ENV", "production")
    monkeypatch.delenv("ALTRULIST_LIVE_INTEGRATIONS", raising=False)
    assert not load_settings(dotenv_path=f).live_integrations
    f.write_text("ALTRULIST_ENV=production\nALTRULIST_LIVE_INTEGRATIONS=true\n")
    monkeypatch.delenv("ALTRULIST_ENV")
    assert not load_settings(dotenv_path=f).live_integrations


def test_missing_dotenv_is_fine(tmp_path, monkeypatch):
    monkeypatch.delenv("ALTRULIST_ENV", raising=False)
    assert load_settings(dotenv_path=tmp_path / "nope").env == "development"


def test_agents_default_disabled_and_shutdown_wins():
    reg = AgentRegistry()
    assert not reg.is_enabled("truly")
    reg.set_enabled("truly", True)
    assert reg.is_enabled("truly")
    assert not reg.is_enabled("truly", load_settings({"ALTRULIST_EMERGENCY_SHUTDOWN": "1"}))
    assert system_status(load_settings({}), reg)["outbound_email"] is False
