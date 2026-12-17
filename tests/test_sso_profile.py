"""WordPress sign-in tokens, profiles, preferences and opt-in history."""

from __future__ import annotations

import base64
import json

import pytest

from altrulist.accounts import AccountError, AccountStore, sso
from altrulist.common import load_settings
from altrulist.directory import DirectoryIndex
from altrulist.truly import EventLog, Truly
from altrulist.web.app import WebApp, WebConfig
from tests.conftest import TODAY
from tests.test_accounts import call
from tests.test_followup import JOURNEY_1, fund_snapshot  # noqa: F401

SECRET = "s" * 40


def b64(d):
    return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()


def test_valid_token_and_rejections():
    now = 1_800_000_000
    tok = sso.mint(SECRET, "wpuser-12345", "nonprofit", "Pat", now=now, jti="a")
    ident = sso.verify(tok, SECRET, now=now + 5)
    assert (ident.sub, ident.role, ident.name) == ("wpuser-12345", "nonprofit", "Pat")
    for bad, why in [(tok[:-3] + "AAA", "bad signature"),
                     (sso.mint(SECRET, "wpuser-12345", now=now, ttl=10), "expired"),
                     (sso.mint("o" * 40, "wpuser-12345", now=now), "wrong secret"),
                     (f"{b64({'alg': 'none'})}.{b64({'sub': 'wpuser-12345', 'aud': 'truly'})}.", "alg none"),
                     ("a.b", "malformed"), ("", "empty")]:
        with pytest.raises(sso.SSOError):
            sso.verify(bad, SECRET, now=now + (100 if why == "expired" else 5))
    with pytest.raises(sso.SSOError):  # secret too short = SSO not configured
        sso.verify(tok, "short", now=now)
    with pytest.raises(sso.SSOError):  # token minted for another audience
        h = tok.split(".")
        import hashlib
        import hmac
        body = b64({"sub": "wpuser-12345", "aud": "other", "iat": now, "exp": now + 100})
        sig = base64.urlsafe_b64encode(hmac.new(SECRET.encode(), f"{h[0]}.{body}".encode(), hashlib.sha256).digest()).rstrip(b"=").decode()
        sso.verify(f"{h[0]}.{body}.{sig}", SECRET, now=now)


def test_replay_guard_one_exchange_per_token():
    g = sso.ReplayGuard(clock=lambda: 1_800_000_000)
    tok = sso.mint(SECRET, "wpuser-12345", now=1_800_000_000, jti="once")
    sso.verify(tok, SECRET, now=1_800_000_001, guard=g)
    with pytest.raises(sso.SSOError):
        sso.verify(tok, SECRET, now=1_800_000_002, guard=g)


def test_profile_and_prefs_validation(tmp_path):
    st = AccountStore(None, "k")
    a = st.register_external("wpuser-12345", "nonprofit", "Pat")
    assert st.register_external("wpuser-12345", "nonprofit", "Pat") == a
    assert st.get_profile(a)["prefs"]["save_history"] is False  # history is opt-in
    out = st.set_profile(a, {"org_name": "Helping Hands", "size": "small"}, {"save_history": True})
    assert out["profile"]["org_name"] == "Helping Hands" and out["prefs"]["save_history"] is True
    for bad in ({"profile": {"password": "x"}}, {"prefs": {"save_history": "yes"}}, {"prefs": {"is_admin": True}}):
        with pytest.raises(AccountError):
            st.set_profile(a, bad.get("profile"), bad.get("prefs"))
    assert st.export(a)["profile"]["org_name"] == "Helping Hands" and st.export(a)["account"]["email"] == ""


@pytest.fixture
def app(fund_snapshot, tmp_path):
    t = Truly(DirectoryIndex(fund_snapshot), events=EventLog(), today=TODAY)
    w = WebApp(t, load_settings({"WP_SSO_SECRET": SECRET}), WebConfig())
    w.accounts = AccountStore(tmp_path / "a.json", "k")
    return w


def test_sso_exchange_isolation_and_history_opt_in(app):
    import time
    tok = sso.mint(SECRET, "wpuser-1111", "nonprofit", "Pat", jti="j1", now=time.time())
    st, d = call(app, "/api/account/sso", {"token": tok})
    assert st == 200 and d["prefs"]["save_history"] is False
    assert call(app, "/api/account/sso", {"token": tok})[0] == 401  # replay refused
    t1 = d["token"]
    t2 = call(app, "/api/account/sso", {"token": sso.mint(SECRET, "wpuser-2222", jti="j2", now=time.time())})[1]["token"]
    _, s = call(app, "/api/session", {})
    sid = s["session_id"]

    def chat(tok):
        h = {"content-type": "application/json", "host": "127.0.0.1", "authorization": f"Bearer {tok}"}
        app.handle("POST", "/api/chat", h, json.dumps({"session_id": sid, "message": JOURNEY_1}).encode(), "127.0.0.1")

    chat(t1)
    assert call(app, "/api/account/list", {"kind": "conversation"}, t1)[1]["items"] == []  # not opted in
    call(app, "/api/account/profile", {"prefs": {"save_history": True}}, t1)
    chat(t1)
    chat(t1)
    mine = call(app, "/api/account/list", {"kind": "conversation"}, t1)[1]["items"]
    assert len(mine) == 1 and mine[0]["data"]["shown"]  # one entry per session, structured only
    assert call(app, "/api/account/list", {}, t2)[1]["items"] == []  # other accounts see nothing
    assert call(app, "/api/account/export", {}, t2)[1]["profile"] == {}
    assert call(app, "/api/account/sso", {"token": "x.y.z"})[0] == 401


def test_sso_disabled_without_secret(fund_snapshot):
    t = Truly(DirectoryIndex(fund_snapshot), events=EventLog(), today=TODAY)
    w = WebApp(t, load_settings({}), WebConfig())
    w.accounts = AccountStore(None, "k")
    assert call(w, "/api/account/sso", {"token": sso.mint(SECRET, "wpuser-1111")})[0] == 401
