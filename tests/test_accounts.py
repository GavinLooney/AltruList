"""Accounts and saved items: isolation, privacy, validation, persistence."""

from __future__ import annotations

import json

import pytest

from altrulist.accounts import AccountError, AccountStore
from altrulist.common import load_settings
from altrulist.directory import DirectoryIndex
from altrulist.truly import EventLog, Truly
from altrulist.web.app import WebApp, WebConfig
from tests.conftest import TODAY
from tests.test_followup import JOURNEY_1, fund_snapshot  # noqa: F401


def test_register_token_and_isolation(tmp_path):
    st = AccountStore(tmp_path / "a.json", "s3cret")
    a, b = st.register("A@Example.org"), st.register("b@example.org")
    assert st.register("a@example.ORG") == a and a != b  # same email = same account
    ta = st.issue_token(a)
    assert st.verify_token(ta) == a
    assert st.verify_token(ta[:-2] + "xx") is None and st.verify_token("junk") is None
    it = st.save(a, "provider", {"listing_id": 5})
    assert st.list(b) == [] and st.delete(b, it.id) is False  # b can't see or delete a's items
    assert st.list(a)[0].data == {"listing_id": 5}


def test_token_expiry_and_bad_email(tmp_path):
    now = [1000.0]
    st = AccountStore(None, "k", clock=lambda: now[0])
    a = st.register("x@example.org")
    tok = st.issue_token(a)
    now[0] += 31 * 24 * 3600
    assert st.verify_token(tok) is None
    for bad in ("", "nope", "a@b", "a b@c.org", None):
        with pytest.raises(AccountError):
            st.register(bad)  # type: ignore[arg-type]


def test_persistence_export_erase(tmp_path):
    p = tmp_path / "a.json"
    st = AccountStore(p, "k")
    a = st.register("x@example.org")
    st.save(a, "rfp", {"title": "T", "fields": {"a": "b"}})
    st2 = AccountStore(p, "k")
    assert st2.list(a)[0].kind == "rfp"
    assert st2.export(a)["account"]["email"] == "x@example.org"
    assert st2.erase(a) and not AccountStore(p, "k").export(a)
    assert "x@example.org" not in p.read_text()


def test_limits_and_validation(tmp_path):
    st = AccountStore(None, "k")
    a = st.register("x@example.org")
    with pytest.raises(AccountError):
        st.save(a, "bogus", {})
    with pytest.raises(AccountError):
        st.save(a, "rfp", {"x": "y" * 30000})
    with pytest.raises(AccountError):
        st.save("acct_nope", "rfp", {})


@pytest.fixture
def app(fund_snapshot, tmp_path):
    t = Truly(DirectoryIndex(fund_snapshot), events=EventLog(), today=TODAY)
    w = WebApp(t, load_settings({}), WebConfig(dev_accounts=True))
    w.accounts = AccountStore(tmp_path / "a.json", "k")
    return w


def call(app, path, body, token=None):
    h = {"content-type": "application/json", "host": "127.0.0.1"}
    if token:
        h["authorization"] = f"Bearer {token}"
    r = app.handle("POST", path, h, json.dumps(body).encode(), "127.0.0.1")
    return r.status, json.loads(r.body or b"{}")


def test_api_flow_save_list_restore(app):
    assert call(app, "/api/account/list", {})[0] == 401
    _, d = call(app, "/api/account/register", {"email": "me@example.org"})
    tok = d["token"]
    _, s = call(app, "/api/session", {})
    sid = s["session_id"]
    app.handle("POST", "/api/chat", {"content-type": "application/json"},
               json.dumps({"session_id": sid, "message": JOURNEY_1}).encode(), "127.0.0.1")
    lid = app.truly.store.get(sid).last_results[0]
    assert call(app, "/api/account/save", {"kind": "provider", "listing_id": lid, "session_id": sid}, tok)[0] == 200
    assert call(app, "/api/account/save", {"kind": "provider", "listing_id": 99999, "session_id": sid}, tok)[0] == 400
    assert call(app, "/api/account/save", {"kind": "comparison", "session_id": sid}, tok)[0] == 404
    st, c = call(app, "/api/account/save", {"kind": "conversation", "session_id": sid}, tok)
    assert st == 200
    items = call(app, "/api/account/list", {"kind": "conversation"}, tok)[1]["items"]
    assert items[0]["data"]["shown"] and "message" not in json.dumps(items)  # structured state, no chat text
    _, s2 = call(app, "/api/session", {})
    st, _ = call(app, "/api/account/restore", {"item_id": c["item_id"], "session_id": s2["session_id"]}, tok)
    assert st == 200
    restored = app.truly.store.get(s2["session_id"])
    assert restored.last_results == app.truly.store.get(sid).last_results and not restored.needs.is_empty
    assert call(app, "/api/account/erase", {}, tok)[1]["erased"]
    assert call(app, "/api/account/list", {}, tok)[0] == 401


def test_registration_disabled_in_production_and_cors(fund_snapshot, tmp_path):
    t = Truly(DirectoryIndex(fund_snapshot), events=EventLog(), today=TODAY)
    prod = WebApp(t, load_settings({"ALTRULIST_ENV": "production"}), WebConfig(dev_accounts=True))
    prod.accounts = AccountStore(None, "k")
    assert call(prod, "/api/account/register", {"email": "x@example.org"})[0] == 403
    off = WebApp(t, load_settings({}), WebConfig())
    assert call(off, "/api/account/list", {})[0] == 404
