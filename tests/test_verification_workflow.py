"""Verification applications: human approval is the only path to a badge."""

from __future__ import annotations

import json
from datetime import date

import pytest

from altrulist.common import load_settings
from altrulist.directory import DirectoryIndex
from altrulist.research.shared import ProposalQueue
from altrulist.truly import EventLog, Truly
from altrulist.truly.applications import ApplicationError, VerificationApplications
from altrulist.truly.verification import badges_from_queue
from altrulist.web.app import WebApp, WebConfig
from tests.conftest import TODAY
from tests.test_followup import fund_snapshot  # noqa: F401

ITEMS = [{"field": "credential", "value": "CFRE certified lead consultant", "evidence_url": "https://cfre.example/registry/123"}]


def test_submit_validation(tmp_path):
    va = VerificationApplications(tmp_path / "a.json", ProposalQueue(None))
    known = {1, 2}
    for bad in ({"listing_id": 9}, {"email": "nope"}, {"items": []}, {"items": [{"field": "paid_featured", "value": "x" * 5, "evidence_url": "https://a.example/x"}]},
                {"items": [{"field": "credential", "value": "ok value", "evidence_url": "javascript:alert(1)"}]},
                {"items": [{"field": "credential", "value": "x", "evidence_url": "https://a.example/x"}]}):
        args = {"listing_id": 1, "email": "v@example.org", "items": ITEMS, **bad}
        with pytest.raises(ApplicationError):
            va.submit(args["listing_id"], args["email"], args["items"], known)
    va.submit(1, "V@Example.org", ITEMS, known)
    with pytest.raises(ApplicationError):  # one open application per listing
        va.submit(1, "v@example.org", ITEMS, known)


def test_no_badge_until_human_approval_then_badge(tmp_path):
    q = ProposalQueue(tmp_path / "p.json")
    va = VerificationApplications(tmp_path / "a.json", q)
    a = va.submit(1, "v@example.org", ITEMS, {1}, today=date(2026, 12, 1))
    assert badges_from_queue(q) == {}  # pending applications confer nothing
    with pytest.raises(ApplicationError):
        va.approve(a.id, "  ")
    assert va.approve(a.id, "Gavin", today=date(2026, 12, 2))
    b = badges_from_queue(q)[1]
    assert b.items[0].reviewer == "Gavin" and b.items[0].source_url.startswith("https://cfre")
    assert not va.approve(a.id, "Gavin")  # already decided
    # persisted, and the applicant email never leaks into the proposal queue
    assert "v@example.org" not in (tmp_path / "p.json").read_text()
    assert VerificationApplications(tmp_path / "a.json", q).items[0].status == "approved"


def test_rejection_confers_nothing(tmp_path):
    q = ProposalQueue(None)
    va = VerificationApplications(None, q)
    a = va.submit(1, "v@example.org", ITEMS, {1})
    assert va.reject(a.id, "Gavin", "evidence link did not load")
    assert badges_from_queue(q) == {} and va.pending() == []


def test_api_public_apply_and_admin_review(fund_snapshot, tmp_path):
    t = Truly(DirectoryIndex(fund_snapshot), events=EventLog(), today=TODAY)
    app = WebApp(t, load_settings({}), WebConfig(admin_token="tok"))
    q = ProposalQueue(None)
    app.applications = VerificationApplications(None, q)
    lid = fund_snapshot.listings[0].id
    H = {"content-type": "application/json", "host": "127.0.0.1"}
    r = app.handle("POST", "/api/verification/apply", H,
                   json.dumps({"listing_id": lid, "email": "v@example.org", "items": ITEMS}).encode(), "127.0.0.1")
    assert r.status == 200
    r = app.handle("POST", "/api/verification/apply", H, json.dumps({"listing_id": lid, "email": "bad", "items": ITEMS}).encode(), "127.0.0.1")
    assert r.status == 400
    aid = app.applications.pending()[0].id
    # admin ops need the admin token (no access without it)
    r = app.handle("POST", "/api/admin/research", H, json.dumps({"op": "app_approve", "id": aid, "reviewer": "G"}).encode(), "127.0.0.1")
    assert r.status in (401, 403)
