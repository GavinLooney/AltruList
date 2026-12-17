"""Verification applications: human approval is the only path to a badge; expiry/renewal/revocation/audit."""

from __future__ import annotations

import json
from datetime import date

import pytest

from altrulist.common import load_settings
from altrulist.directory import DirectoryIndex
from altrulist.directory.changes import AuditLog
from altrulist.truly import EventLog, Truly
from altrulist.truly.applications import ApplicationError, VerificationApplications
from altrulist.web.app import WebApp, WebConfig
from tests.conftest import TODAY
from tests.test_followup import fund_snapshot  # noqa: F401

ITEMS = [{"field": "credential", "value": "CFRE certified lead consultant", "evidence_url": "https://cfre.example/registry/123"}]
D0 = date(2026, 12, 1)
SITE = "https://covenant.example"


def new(tmp_path=None, audit=None):
    return VerificationApplications(tmp_path / "a.json" if tmp_path else None, audit)


def submit(va, email="Pat@covenant.example", lid=1, today=D0, items=ITEMS):
    return va.submit(lid, email, items, {1, 2}, today=today, website=SITE, name="Covenant Philanthropic Solutions")


def test_submit_validation():
    va = new()
    for bad in ({"listing_id": 9}, {"email": "nope"}, {"items": []},
                {"items": [{"field": "paid_featured", "value": "x" * 5, "evidence_url": "https://a.example/x"}]},
                {"items": [{"field": "credential", "value": "ok value", "evidence_url": "javascript:alert(1)"}]},
                {"items": [{"field": "credential", "value": "x", "evidence_url": "https://a.example/x"}]}):
        args = {"listing_id": 1, "email": "v@example.org", "items": ITEMS, **bad}
        with pytest.raises(ApplicationError):
            va.submit(args["listing_id"], args["email"], args["items"], {1, 2})
    for _ in range(3):
        submit(va, email="v@example.org")
    with pytest.raises(ApplicationError):  # bounded, so junk can't lock the real owner out forever
        submit(va)


def test_no_badge_until_human_approval_with_attestation():
    va = new()
    a = submit(va)
    assert va.badges(D0) == {}
    with pytest.raises(ApplicationError):
        va.approve(a.id, "  ", D0, evidence_checked=True)
    with pytest.raises(ApplicationError):  # must attest the evidence was actually checked
        va.approve(a.id, "Gavin", D0)
    assert va.approve(a.id, "Gavin", D0, evidence_checked=True)
    b = va.badges(D0)[1]
    assert b.items[0].reviewer == "Gavin" and b.items[0].source_url.startswith("https://cfre")
    assert not va.approve(a.id, "Gavin", D0, evidence_checked=True)


def test_identity_flags_require_reviewer_explanation():
    va = new()
    a = submit(va, email="someone@gmail.com")
    assert any(s["result"] == "warn" for s in a.identity)
    with pytest.raises(ApplicationError):
        va.approve(a.id, "Gavin", D0, evidence_checked=True)
    assert va.approve(a.id, "Gavin", D0, evidence_checked=True,
                      identity_note="Called the listed number and confirmed with the owner.")
    b = new()
    ok = submit(b)
    assert ok.identity[0]["result"] == "pass"  # email domain matches the listing website
    other = submit(new(), email="x@elsewhere.org")
    assert other.identity[0]["result"] == "mismatch"


def test_evidence_page_name_check_is_advisory():
    va = new()
    a = va.submit(1, "pat@covenant.example", ITEMS, {1}, today=D0, website=SITE,
                  name="Covenant Philanthropic Solutions", page_text=lambda u: "Directory entry: Covenant Philanthropic Solutions, CFRE")
    assert any(s["result"] == "pass" and "name appears" in s["note"] for s in a.identity)
    b = va.recheck_identity(a.id, SITE, "Covenant Philanthropic Solutions", lambda u: "Some other company entirely")
    assert b and any(s["result"] == "mismatch" for s in va.items[0].identity)


def test_expiry_renewal_and_revocation():
    va = new()
    a = submit(va)
    va.approve(a.id, "Gavin", D0, evidence_checked=True)
    assert 1 in va.badges(date(2027, 11, 30)) and 1 not in va.badges(date(2027, 12, 2))  # expires after 365 days
    assert va.public(1, date(2027, 12, 2))["status"] == "expired"
    with pytest.raises(ApplicationError):  # too early to renew
        submit(va, today=date(2027, 1, 5))
    r = submit(va, today=date(2027, 10, 20))
    assert r.renewal_of == a.id
    va.approve(r.id, "Gavin", date(2027, 10, 21), evidence_checked=True)
    assert va.items[0].status == "superseded" and 1 in va.badges(date(2028, 6, 1))
    assert va.revoke(1, "Gavin", "Credential lapsed", date(2027, 11, 1)) and va.badges(date(2027, 11, 2)) == {}
    assert va.public(1, date(2027, 11, 2))["status"] == "revoked"
    with pytest.raises(ApplicationError):
        va.revoke(1, "Gavin", "x")


def test_audit_history_hash_chain_and_privacy(tmp_path):
    audit = AuditLog(tmp_path / "audit.jsonl")
    va = new(tmp_path, audit)
    a = submit(va)
    va.approve(a.id, "Gavin", D0, evidence_checked=True)
    va.revoke(1, "Gavin", "Credential lapsed", D0)
    assert [h["action"] for h in va.items[0].history] == ["submitted", "approved", "revoked"]
    assert len(audit.rows) == 3 and audit.rows[2]["prev"] == audit.rows[1]["hash"]
    pub = json.dumps(va.public(1, D0))
    assert "pat@" not in pub.lower() and "covenant.example" not in pub
    assert VerificationApplications(tmp_path / "a.json").items[0].status == "revoked"  # persisted


def test_pending_and_rejected_confer_nothing():
    va = new()
    a = submit(va)
    assert va.badges(D0) == {} and va.public(1, D0)["verified"] is False
    assert va.reject(a.id, "Gavin", "evidence link did not load", D0)
    assert va.badges(D0) == {}


@pytest.fixture
def app(fund_snapshot):
    t = Truly(DirectoryIndex(fund_snapshot), events=EventLog(), today=TODAY)
    w = WebApp(t, load_settings({}), WebConfig(admin_token="tok"))
    w.applications = VerificationApplications(None)
    t.badge_sources = [w.applications.badges]
    return w


H = {"content-type": "application/json", "host": "127.0.0.1"}


def post(app, path, data, headers=None):
    r = app.handle("POST", path, headers or H, json.dumps(data).encode(), "127.0.0.1")
    return r.status, json.loads(r.body or b"{}")


def test_api_apply_status_admin_and_badge_on_cards(app, fund_snapshot):
    lid = fund_snapshot.listings[0].id
    assert post(app, "/api/verification/lookup", {"q": fund_snapshot.listings[0].name[:6]})[1]["matches"]
    st, d = post(app, "/api/verification/apply", {"listing_id": lid, "email": "v@example.org", "items": ITEMS})
    assert st == 200 and post(app, "/api/verification/apply", {"listing_id": lid, "email": "bad", "items": ITEMS})[0] == 400
    assert post(app, "/api/verification/status", {"listing_id": lid})[1]["verified"] is False
    aid = app.applications.pending()[0].id
    # admin ops need the admin cookie
    assert post(app, "/api/admin/verification", {"op": "approve", "id": aid, "reviewer": "G"})[0] == 401
    adm = {**H, "Cookie": "truly_admin=" + app._session_cookie_value()}
    assert post(app, "/api/admin/verification", {"op": "list"}, adm)[1]["pending"][0]["id"] == aid
    assert post(app, "/api/admin/verification", {"op": "approve", "id": aid, "reviewer": "G"}, adm)[0] == 400  # no attestation
    # the unfamiliar-domain mismatch needs an explanation too
    st, out = post(app, "/api/admin/verification", {"op": "approve", "id": aid, "reviewer": "G", "evidence_checked": True,
                                                    "identity_note": "Confirmed by phone with the listing owner."}, adm)
    assert st == 200 and out["ok"]
    pub = post(app, "/api/verification/status", {"listing_id": lid})[1]
    assert pub["verified"] and "v@example.org" not in json.dumps(pub)
    assert post(app, "/api/admin/verification", {"op": "advantage", "value": 5}, adm)[1]["advantage"] == 0.10  # clamped
    assert post(app, "/api/admin/verification", {"op": "revoke", "listing_id": lid, "reviewer": "G", "reason": "lapsed"}, adm)[0] == 200
    assert post(app, "/api/verification/status", {"listing_id": lid})[1]["verified"] is False
