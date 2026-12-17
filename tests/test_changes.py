"""Continuous synchronization: change processing, webhook, incremental poll, scheduling, pages."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import replace

import pytest

from altrulist.common import Settings
from altrulist.directory import DirectoryIndex, Review, SnapshotCache
from altrulist.directory.changes import (
    AuditLog,
    ChangeEvent,
    ChangeLedger,
    ChangeProcessor,
    RetryPolicy,
    parse_webhook,
)
from altrulist.directory.pages import PageResult, PageWatcher, allowed_pages
from altrulist.directory.sync import SchedulerConfig, SyncLog, SyncScheduler, incremental_sync
from altrulist.truly import EventLog, Truly
from altrulist.web import WebApp, WebConfig
from altrulist.wordpress.geodir import ListingStub, listing_from_api, review_from_api
from tests.conftest import row

NOW = 1_800_000_000.0


class FakeFetcher:
    def __init__(self, listings=None, reviews=None, fail=0):
        self.listings, self.reviews, self.fail, self.calls = listings or {}, reviews or {}, fail, 0

    def fetch_listing(self, lid, categories):
        self.calls += 1
        if self.fail:
            self.fail -= 1
            raise RuntimeError("API down")
        return self.listings.get(lid)

    def fetch_review(self, rid):
        return self.reviews.get(rid)


def L(i, title, cats, modified="2026-06-01T00:00:00", **kw):
    r = row(i, title, cats, modified=modified, **kw)
    return listing_from_api(r)


def R(i, lid, rating=5, text="", modified="2026-06-02T00:00:00", **kw):
    return Review(i, lid, rating, text, modified, modified, **kw)


@pytest.fixture
def proc(convo_snapshot, tmp_path):
    cache = SnapshotCache(tmp_path / "snap.json")
    p = ChangeProcessor(cache, convo_snapshot, ChangeLedger(None), AuditLog(None),
                        clock=lambda: NOW, sleep=lambda s: None)
    p.ledger.seed_from(convo_snapshot)
    return p


def ev(kind, eid, modified, entity=None, event_id=None, payload=None, source="poll"):
    return ChangeEvent(event_id or f"t:{kind}:{eid}:{modified}", kind, eid, modified, source,
                       payload, entity)


# ---------------- listings ----------------
def test_new_listing_applied_and_searchable(proc):
    new = L(500, "Zephyr Fundraising", ["Campaign Management"], city="Reno", region="Nevada")
    out = proc.process(ev("listing.upsert", 500, new.modified, new))
    assert out.status == "applied"
    assert 500 in {x.id for x in proc.snapshot.listings}
    assert any(m.listing.id == 500 for m in DirectoryIndex(proc.snapshot).search("campaign").matches)


def test_duplicate_event_id_ignored(proc):
    new = L(500, "Zephyr", ["Campaign Management"])
    e = ev("listing.upsert", 500, new.modified, new, event_id="same")
    assert proc.process(e).status == "applied"
    assert proc.process(e).status == "duplicate"
    n = len(proc.snapshot.listings)
    assert proc.process(e).status == "duplicate" and len(proc.snapshot.listings) == n


def test_same_content_new_event_is_unchanged(proc):
    new = L(500, "Zephyr", ["Campaign Management"])
    proc.process(ev("listing.upsert", 500, new.modified, new, event_id="a"))
    assert proc.process(ev("listing.upsert", 500, new.modified, new, event_id="b")).status == "unchanged"


def test_out_of_order_older_update_is_stale(proc):
    v2 = L(500, "Zephyr v2", ["Campaign Management"], modified="2026-07-01T00:00:00")
    v1 = L(500, "Zephyr v1", ["Campaign Management"], modified="2026-06-01T00:00:00")
    assert proc.process(ev("listing.upsert", 500, v2.modified, v2)).status == "applied"
    assert proc.process(ev("listing.upsert", 500, v1.modified, v1)).status == "stale"
    assert next(x for x in proc.snapshot.listings if x.id == 500).name == "Zephyr v2"


def test_update_changes_services(proc):
    old = next(x for x in proc.snapshot.listings if x.id == 5)
    upd = replace(old, categories=(*old.categories, "Wealth Screening"), modified="2026-09-01T00:00:00")
    assert proc.process(ev("listing.upsert", 5, upd.modified, upd)).status == "applied"
    assert "Wealth Screening" in next(x for x in proc.snapshot.listings if x.id == 5).categories


@pytest.mark.parametrize("kind", ["listing.unpublish", "listing.delete"])
def test_removed_listing_leaves_search_and_tombstone_blocks_late_update(proc, kind):
    old = next(x for x in proc.snapshot.listings if x.id == 5)
    assert proc.process(ev(kind, 5, "2026-10-01T00:00:00")).status == "applied"
    assert 5 not in {x.id for x in proc.snapshot.listings}
    late = replace(old, name="Zombie", modified="2026-09-15T00:00:00")  # older than the removal
    assert proc.process(ev("listing.upsert", 5, late.modified, late)).status == "stale"
    assert 5 not in {x.id for x in proc.snapshot.listings}
    back = replace(old, modified="2026-11-01T00:00:00")  # legitimately re-published later
    assert proc.process(ev("listing.upsert", 5, back.modified, back)).status == "applied"


def test_removing_unknown_listing_is_harmless(proc):
    assert proc.process(ev("listing.delete", 99999, "2026-10-01T00:00:00")).status == "unchanged"


def test_unknown_kind_and_missing_entity_rejected(proc):
    assert proc.process(ChangeEvent("x1", "listing.explode", 1)).status == "rejected"
    assert proc.process(ChangeEvent("x2", "listing.upsert", None)).status == "rejected"
    assert proc.process(ChangeEvent("", "listing.upsert", 1)).status == "rejected"


# ---------------- reviews and ratings ----------------
def test_review_add_edit_remove_recomputes_rating(proc):
    lid = 5
    assert proc.process(ev("review.upsert", 1, "2026-06-02T00:00:00", R(1, lid, 5))).status == "applied"
    x = next(x for x in proc.snapshot.listings if x.id == lid)
    assert (x.rating, x.rating_count) == (5.0, 1)
    proc.process(ev("review.upsert", 2, "2026-06-03T00:00:00", R(2, lid, 3, modified="2026-06-03T00:00:00")))
    x = next(x for x in proc.snapshot.listings if x.id == lid)
    assert (x.rating, x.rating_count) == (4.0, 2)
    edited = R(2, lid, 1, "changed my mind", modified="2026-06-10T00:00:00")
    assert proc.process(ev("review.upsert", 2, edited.modified, edited)).status == "applied"
    assert next(x for x in proc.snapshot.listings if x.id == lid).rating == 3.0
    assert proc.process(ev("review.delete", 2, "2026-06-11T00:00:00")).status == "applied"
    x = next(x for x in proc.snapshot.listings if x.id == lid)
    assert (x.rating, x.rating_count) == (5.0, 1)
    proc.process(ev("review.delete", 1, "2026-06-12T00:00:00"))
    x = next(x for x in proc.snapshot.listings if x.id == lid)
    assert (x.rating, x.rating_count) == (0.0, 0) and not proc.snapshot.reviews
    assert proc.stats["rating_changes"] >= 4 and proc.rating_changes


def test_old_review_edit_cannot_overwrite_newer(proc):
    newer = R(1, 5, 2, "newer", modified="2026-08-01T00:00:00")
    older = R(1, 5, 5, "older", modified="2026-07-01T00:00:00")
    proc.process(ev("review.upsert", 1, newer.modified, newer))
    assert proc.process(ev("review.upsert", 1, older.modified, older)).status == "stale"
    assert proc.snapshot.reviews[0].rating == 2


def test_deleted_review_cannot_be_resurrected_by_late_event(proc):
    r = R(1, 5, 5, modified="2026-07-01T00:00:00")
    proc.process(ev("review.upsert", 1, r.modified, r))
    proc.process(ev("review.delete", 1, "2026-08-01T00:00:00"))
    assert proc.process(ev("review.upsert", 1, r.modified, r, event_id="late")).status == "stale"
    assert not proc.snapshot.reviews


def test_unapproved_or_spam_review_payload_rejected(proc):
    for status in ("hold", "spam", "trash"):
        raw = {"id": 7, "post": 5, "rating": 5, "content": "x", "status": status}
        assert review_from_api(raw) is None
    out = proc.process(ChangeEvent("rv", "review.upsert", 7, "", "webhook",
                                   {"id": 7, "post": 5, "rating": 5, "status": "hold"}))
    assert out.status == "rejected" and not proc.snapshot.reviews


def test_review_parser_ignores_author_and_pii():
    r = review_from_api({"id": 3, "post": 5, "rating": 4, "status": "approved",
                         "content": {"rendered": "<p>Great! mail me bob@x.org or 555-123-4567</p>"},
                         "author_name": "Bob Smith", "author_email": "bob@x.org"})
    assert r and "bob" not in json.dumps(r.to_dict()).lower() and "555" not in r.text
    assert review_from_api({"id": 3, "post": 5, "rating": 9, "status": "approved"}) is None


def test_listing_removal_drops_its_reviews(proc):
    proc.process(ev("review.upsert", 1, "2026-06-02T00:00:00", R(1, 5)))
    proc.process(ev("listing.unpublish", 5, "2026-10-01T00:00:00"))
    assert not proc.snapshot.reviews


# ---------------- private events, retries, audit ----------------
def test_registration_events_are_counted_only(proc):
    out = proc.process(ChangeEvent("reg1", "registration.vendor", 77, "", "webhook",
                                   {"email": "secret@x.org", "name": "Jane"}))
    assert out.status == "applied"
    day = next(iter(proc.ledger.registrations))
    assert proc.ledger.registrations[day] == {"vendor": 1}
    blob = json.dumps(proc.ledger.registrations) + json.dumps(proc.audit.rows)
    assert "secret@x.org" not in blob and "Jane" not in blob
    ev2 = parse_webhook({"kind": "registration.nonprofit", "event_id": "r2", "entity_id": 5,
                         "data": {"email": "a@b.org"}})
    assert ev2.entity_id is None and ev2.payload is None


def test_fetch_failures_retry_with_bounded_backoff_then_fail(convo_snapshot):
    sleeps = []
    f = FakeFetcher(fail=99)
    p = ChangeProcessor(None, convo_snapshot, ChangeLedger(None), AuditLog(None), f,
                        retry=RetryPolicy(3, 2.0, 5.0), sleep=sleeps.append)
    out = p.process(ChangeEvent("e1", "listing.upsert", 500))
    assert out.status == "failed" and f.calls == 3 and sleeps == [2.0, 4.0]
    assert not p.ledger.seen("e1")  # failed events stay retryable


def test_transient_failure_recovers(convo_snapshot):
    f = FakeFetcher({500: L(500, "Zephyr", ["Campaign Management"])}, fail=2)
    p = ChangeProcessor(None, convo_snapshot, ChangeLedger(None), AuditLog(None), f,
                        sleep=lambda s: None)
    assert p.process(ChangeEvent("e1", "listing.upsert", 500, "2026-06-01T00:00:00")).status == "applied"
    assert p.ledger.seen("e1")


def test_audit_chain_detects_tampering(proc):
    for i in range(4):
        proc.process(ChangeEvent(f"a{i}", "listing.delete", 9000 + i, "2026-01-01T00:00:00"))
    assert proc.audit.verify() and len(proc.audit.rows) == 4
    proc.audit.rows[1]["outcome"] = "applied"
    assert not proc.audit.verify()


def test_audit_never_contains_vendor_content(proc):
    new = L(500, "Zephyr Fundraising SECRETWORD", ["Campaign Management"],
            desc="SECRETDESCRIPTION")
    proc.process(ev("listing.upsert", 500, new.modified, new))
    assert "SECRET" not in json.dumps(proc.audit.rows)


def test_ledger_persists_across_restarts(tmp_path, convo_snapshot):
    path = tmp_path / "ledger.json"
    p = ChangeProcessor(None, convo_snapshot, ChangeLedger(path), AuditLog(None))
    new = L(500, "Zephyr", ["Campaign Management"])
    p.process_all([ev("listing.upsert", 500, new.modified, new, event_id="persist-me")])
    p2 = ChangeProcessor(None, p.snapshot, ChangeLedger(path), AuditLog(None))
    assert p2.process(ev("listing.upsert", 500, new.modified, new, event_id="persist-me")).status \
        == "duplicate"


def test_cache_saved_only_on_change(proc, tmp_path):
    cache = proc.cache
    assert not cache.path.exists()
    proc.process_all([ev("listing.delete", 123456, "2026-01-01T00:00:00")])
    assert not cache.path.exists()  # nothing changed, nothing written
    new = L(500, "Zephyr", ["Campaign Management"])
    proc.process_all([ev("listing.upsert", 500, new.modified, new)])
    assert cache.load() and 500 in {x.id for x in cache.load().listings}


# ---------------- webhook ----------------
SECRET = "test-webhook-secret"


def _app(convo_snapshot, secret=SECRET, tmp_path=None):
    proc = ChangeProcessor(None, convo_snapshot, ChangeLedger(None), AuditLog(None),
                           clock=lambda: NOW)
    proc.ledger.seed_from(convo_snapshot)
    factory = lambda snap: Truly(DirectoryIndex(snap), events=EventLog())
    app = WebApp(factory(convo_snapshot), Settings(wp_webhook_secret=secret), WebConfig(),
                 processor=proc, engine_factory=factory, clock=lambda: NOW)
    return app, proc


def _post(app, body: dict | bytes, *, secret=SECRET, ts=None, sig=None, ip="203.0.113.9"):
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    ts = str(int(NOW) if ts is None else ts)
    sig = sig if sig is not None else hmac.new(secret.encode(), ts.encode() + b"." + raw,
                                               hashlib.sha256).hexdigest()
    h = {"Content-Type": "application/json", "X-Altrulist-Timestamp": ts,
         "X-Altrulist-Signature": f"sha256={sig}", "Host": "localhost"}
    r = app.handle("POST", "/api/webhooks/wordpress", h, raw, ip)
    return r.status, json.loads(r.body)


NEW_ROW = row(600, "Nimbus Capital Campaigns", ["Campaign Management", "Feasibility and Planning Studies"],
              city="Reno", region="Nevada", sa="Nationwide",
              desc="We run capital campaign counsel for nonprofits.", modified="2026-12-01T00:00:00")


def test_webhook_adds_vendor_and_truly_recommends_it(convo_snapshot):
    app, _ = _app(convo_snapshot)
    before = app.truly.ask("We need a capital campaign consultant")
    assert "Nimbus Capital Campaigns" not in [r.listing.name for r in before.recommendations]
    status, body = _post(app, {"event_id": "wp-1", "kind": "listing.upsert", "entity_id": 600,
                               "modified": "2026-12-01T00:00:00", "data": NEW_ROW})
    assert status == 202 and body["status"] == "applied"
    app.truly._default_session = None
    after = app.truly.ask("We need a capital campaign consultant")
    assert "Nimbus Capital Campaigns" in [r.listing.name for r in after.recommendations]


def test_webhook_rejects_bad_signature_stale_timestamp_and_replay(convo_snapshot):
    app, proc = _app(convo_snapshot)
    ev_body = {"event_id": "wp-2", "kind": "listing.delete", "entity_id": 5, "modified": "2026-12-01T00:00:00"}
    assert _post(app, ev_body, sig="0" * 64)[0] == 401
    assert _post(app, ev_body, secret="wrong")[0] == 401
    assert _post(app, ev_body, ts=int(NOW) - 3600)[0] == 401
    assert _post(app, ev_body, ts="abc")[0] == 401
    assert 5 in {x.id for x in proc.snapshot.listings}  # nothing applied by rejected calls
    assert _post(app, ev_body)[1]["status"] == "applied"
    assert _post(app, ev_body)[1]["status"] == "duplicate"  # replay of a valid message
    assert 5 not in {x.id for x in app.truly.index.snapshot.listings}


def test_webhook_disabled_without_secret_and_validates_body(convo_snapshot):
    app, _ = _app(convo_snapshot, secret="")
    assert _post(app, {"event_id": "x", "kind": "listing.delete", "entity_id": 1}, secret="")[0] == 503
    app, _ = _app(convo_snapshot)
    assert _post(app, b"not json")[0] == 400
    assert _post(app, {"event_id": "x", "kind": "evil.kind"})[0] == 400
    assert _post(app, {"event_id": "x", "kind": "listing.delete", "entity_id": "1; DROP"})[0] == 400
    assert _post(app, b"x" * 70_000)[0] == 413


def test_webhook_registration_stays_private(convo_snapshot):
    app, proc = _app(convo_snapshot)
    _post(app, {"event_id": "reg-9", "kind": "registration.nonprofit", "data": {"email": "me@x.org"}})
    assert "me@x.org" not in json.dumps(proc.audit.rows) + json.dumps(proc.ledger.registrations)
    ask = app.truly.ask("how many nonprofits registered today?")
    assert "registered" not in ask.text.lower() or "can't" in ask.text.lower() or ask.kind != "find"


# ---------------- incremental poll ----------------
class FakeClient:
    def __init__(self, listings, reviews=(), fail=None):
        self.listings = {x.id: x for x in listings}
        self.reviews = list(reviews)
        self.fail, self.detail_fetches, self.stub_calls = fail, 0, 0

    def fetch_listing_stubs(self):
        self.stub_calls += 1
        if self.fail:
            raise RuntimeError(self.fail)
        return [ListingStub(x.id, x.modified) for x in self.listings.values()]

    def fetch_listing(self, lid, categories):
        self.detail_fetches += 1
        return self.listings.get(lid)

    def fetch_reviews(self):
        return list(self.reviews)


def _poller(convo_snapshot):
    p = ChangeProcessor(None, convo_snapshot, ChangeLedger(None), AuditLog(None), clock=lambda: NOW)
    p.ledger.seed_from(convo_snapshot)
    return p


def test_incremental_idle_downloads_no_details(convo_snapshot):
    client = FakeClient(convo_snapshot.listings)
    rep = incremental_sync(client, _poller(convo_snapshot))
    assert rep.status == "ok" and not rep.changed and client.detail_fetches == 0
    assert client.stub_calls == 1


def test_incremental_fetches_only_changed_and_detects_removals(convo_snapshot):
    items = list(convo_snapshot.listings)
    changed = replace(items[0], name="Renamed Vendor", modified="2026-11-11T00:00:00")
    new = L(700, "Brand New Vendor", ["Campaign Management"])
    client = FakeClient([changed, *items[2:], new])  # items[1] vanished
    p = _poller(convo_snapshot)
    rep = incremental_sync(client, p)
    assert rep.status == "ok" and client.detail_fetches == 2
    assert rep.added == (700,) and rep.updated == (items[0].id,) and rep.removed_or_unpublished == (items[1].id,)
    assert incremental_sync(client, p).changed is False  # idempotent: a second poll sees nothing


def test_incremental_mass_removal_is_suspicious_and_keeps_data(convo_snapshot):
    client = FakeClient(list(convo_snapshot.listings)[:3])
    p = _poller(convo_snapshot)
    n = len(p.snapshot.listings)
    rep = incremental_sync(client, p)
    assert rep.status == "suspicious" and len(p.snapshot.listings) == n


def test_incremental_api_failure_falls_back_and_logs(convo_snapshot, tmp_path):
    log = SyncLog(tmp_path / "sync.jsonl")
    rep = incremental_sync(FakeClient(convo_snapshot.listings, fail="boom"), _poller(convo_snapshot), log)
    assert rep.status == "fallback" and rep.used_cache and "boom" in rep.error
    assert log.last()["mode"] == "incremental"


def test_incremental_review_changes_flow_to_ratings(convo_snapshot):
    p = _poller(convo_snapshot)
    r1 = R(1, 5, 5)
    client = FakeClient(convo_snapshot.listings, [r1])
    rep = incremental_sync(client, p)
    assert rep.reviews_changed == 1
    assert next(x for x in p.snapshot.listings if x.id == 5).rating == 5.0
    client.reviews = [R(1, 5, 2, "edited", modified="2026-06-09T00:00:00")]
    incremental_sync(client, p)
    assert next(x for x in p.snapshot.listings if x.id == 5).rating == 2.0


# ---------------- scheduler ----------------
def test_scheduler_runs_incremental_every_15_minutes_and_full_nightly():
    from altrulist.directory.sync import SyncReport
    t = [time.mktime(time.strptime("2026-12-16 10:00", "%Y-%m-%d %H:%M")) - time.timezone]
    ran, results = [], {"ok": True}
    def job(name):
        def run():
            ran.append(name)
            return SyncReport("ok" if results["ok"] else "fallback", t[0], t[0],
                              error="" if results["ok"] else "down")
        return run
    s = SyncScheduler(ChangeLedger(None), job("incremental"), job("full"),
                      SchedulerConfig(full_hour_utc=3), clock=lambda: t[0])
    assert s.tick() is not None and ran == ["full"]  # first ever run reconciles fully
    assert s.tick() is None
    t[0] += 10 * 60
    assert s.tick() is None
    t[0] += 6 * 60
    s.tick()
    assert ran == ["full", "incremental"]
    t[0] += 15 * 60
    results["ok"] = False
    s.tick()
    assert ran[-1] == "incremental" and s.ledger.meta["failures"] == 1
    t[0] += 30
    assert s.tick() is None  # backing off after a failure
    t[0] += 61
    s.tick()
    assert s.ledger.meta["failures"] == 2
    assert s.ledger.meta["next_retry_at"] - t[0] == pytest.approx(120, abs=1)  # doubled, bounded


def test_scheduler_backoff_is_bounded():
    from altrulist.directory.sync import SyncReport
    ledger = ChangeLedger(None)
    ledger.meta["failures"] = 30
    s = SyncScheduler(ledger, lambda: SyncReport("failed", 0, 0, error="x"),
                      lambda: SyncReport("failed", 0, 0, error="x"), clock=lambda: 1000.0)
    s.run("incremental")
    assert ledger.meta["next_retry_at"] - 1000.0 <= SchedulerConfig().backoff_max_s


# ---------------- page watcher ----------------
PRICE_PAGE = b"<html><body><h1>Join</h1><p>Searching AltruList is free for nonprofits. $49 per year</p></body></html>"


def test_page_watcher_uses_conditional_requests_and_detects_change(tmp_path):
    w = PageWatcher(tmp_path / "pages.json", sleep=lambda s: None)
    url = "https://altrulist.com/join-our-pro-network/"
    calls = []

    def fetch(u, headers):
        calls.append((u, dict(headers)))
        if headers.get("If-None-Match") == "v1":
            return PageResult(304)
        return PageResult(200, PRICE_PAGE, "v1")
    w.check(fetch, [url])
    rep = w.check(fetch, [url])
    assert rep.not_modified == 1 and calls[1][1]["If-None-Match"] == "v1"
    changed = b"<html><body><p>Searching AltruList is free for nonprofits. $59 per year</p></body></html>"
    rep = w.check(lambda u, h: PageResult(200, changed, "v2"), [url])
    assert rep.changed == [url]
    assert any(a.problem == "price_changed" and "59" in a.detail for a in rep.alerts)
    assert "59" not in json.dumps({k: v.get("hash") for k, v in w.state.items()})  # hashes only


def test_page_watcher_never_fetches_outside_allow_list(tmp_path):
    w = PageWatcher(None, sleep=lambda s: None)
    called = []
    rep = w.check(lambda u, h: called.append(u) or PageResult(200, b"x"),
                  ["https://altrulist.com/my-account/", "https://evil.example/", "http://altrulist.com/"])
    assert not called and len(rep.skipped_private) == 3
    assert all("account" not in u and "checkout" not in u for u in allowed_pages())


def test_page_watcher_flags_missing_source_quote(tmp_path):
    w = PageWatcher(None, sleep=lambda s: None)
    rep = w.check(lambda u, h: PageResult(200, b"<p>Totally different page</p>"),
                  ["https://altrulist.com/join-our-pro-network/"])
    assert any(a.problem == "quote_missing" for a in rep.alerts)


def test_page_watcher_handles_errors_without_crashing():
    def boom(u, h):
        raise OSError("down")
    rep = PageWatcher(None, sleep=lambda s: None).check(boom, ["https://altrulist.com/about/"])
    assert rep.errors and rep.checked == 0


# ---------------- snapshot schema ----------------
def test_snapshot_v3_roundtrip_and_v2_compat(convo_snapshot):
    snap = replace(convo_snapshot, reviews=(R(1, 5, 4, "good"),))
    from altrulist.directory import Snapshot
    again = Snapshot.from_dict(json.loads(json.dumps(snap.to_dict())))
    assert again.reviews == snap.reviews
    old = snap.to_dict()
    old["schema_version"] = 2
    del old["reviews"]
    assert Snapshot.from_dict(old).reviews == ()
