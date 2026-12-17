import pytest

from altrulist.directory.models import Category, Listing, Snapshot
from altrulist.letitia import drafts, reports
from altrulist.letitia.__main__ import main
from altrulist.letitia.funnel import FunnelError, ProspectDB, Stage


def snap():
    ls = tuple(Listing(id=i, name=f"V{i}", url="https://x/", categories=("Training",),
                       region="CA", website=f"https://v{i}.com") for i in range(3))
    return Snapshot(ls, (Category(1, "Training"), Category(2, "Grant Writing")), 0.0)


@pytest.fixture
def db():
    d = ProspectDB(":memory:", snap())
    yield d
    d.close()


def qualified(db, name="Acme Consulting", site="https://acme.org", cat="Training"):
    p, _ = db.add(name, website=site, category=cat, source="manual", source_url="https://acme.org/about")
    db.add_source(p.id, "https://acme.org/about", "Acme serves nonprofits in capital campaigns")
    return db.advance(p.id, Stage.QUALIFIED)


def test_dedupe_by_domain_and_name(db):
    a, c1 = db.add("Acme Inc", website="https://www.acme.org/x")
    b, c2 = db.add("ACME, LLC", website="http://acme.org")
    assert c1 and not c2 and a.id == b.id
    _, c3 = db.add("Beta Co", state="TX"); _, c4 = db.add("The Beta Company", state="tx")
    assert c3 and not c4


def test_existing_listing_flagged(db):
    p, _ = db.add("Whoever", website="https://v1.com")
    assert p.existing_listing


def test_qualification_needs_source_and_category(db):
    p, _ = db.add("NoSrc", category="Training")
    with pytest.raises(FunnelError):
        db.advance(p.id, Stage.QUALIFIED)


def test_cannot_approve_without_draft_or_approver_or_skip_to_contact(db):
    p = qualified(db)
    with pytest.raises(FunnelError):
        db.advance(p.id, Stage.APPROVED, by="Chris")
    db.advance(p.id, Stage.DRAFTED)
    with pytest.raises(FunnelError):
        db.advance(p.id, Stage.APPROVED)
    with pytest.raises(FunnelError):
        db.advance(p.id, Stage.CONTACTED)
    db.advance(p.id, Stage.APPROVED, by="Chris")
    assert db.advance(p.id, Stage.CONTACTED).stage is Stage.CONTACTED
    with pytest.raises(FunnelError):
        db.advance(p.id, Stage.QUALIFIED)  # no going back


def test_unsubscribe_suppresses_and_blocks_readd(db):
    p, _ = db.add("Gone", website="https://gone.org", contact_email="a@gone.org")
    db.unsubscribe(p.id)
    with pytest.raises(FunnelError):
        db.advance(p.id, Stage.QUALIFIED)
    assert db.is_suppressed("A@gone.org")
    with pytest.raises(FunnelError):
        db.add("Gone Again", website="https://other.com", contact_email="a@gone.org")


def test_nonprofit_cannot_have_vendor_stages(db):
    p, _ = db.add("Help Org", "nonprofit")
    with pytest.raises(FunnelError):
        db.advance(p.id, Stage.LISTING_COMPLETED)


def full_member(db, name, site, plan=""):
    p = qualified(db, name, site)
    for s in (Stage.DRAFTED,):
        db.advance(p.id, s)
    db.advance(p.id, Stage.APPROVED, by="Chris")
    for s in (Stage.CONTACTED, Stage.RESPONDED, Stage.REGISTERED, Stage.LISTING_COMPLETED):
        db.advance(p.id, s)
    return db.advance(p.id, Stage.ACTIVE_FOUNDING_MEMBER, trial_start="2027-01-01")


def test_trial_dates_and_conversion_revenue(db):
    m = full_member(db, "A", "https://a.org")
    assert m.trial_end == "2027-07-01"  # six calendar months
    m2 = full_member(db, "B", "https://b.org")
    with pytest.raises(FunnelError):
        db.advance(m2.id, Stage.CONVERTED)
    db.advance(m2.id, Stage.CONVERTED, plan="annual")
    rep = reports.funnel_report(db, today="2027-06-01")
    assert rep["active_founding_members"] == 1
    assert rep["trial_expirations"][0]["days_left"] == 30
    assert rep["recurring_revenue_monthly"]["actual"] == round(50 / 12, 2)
    assert rep["paid_conversions"]["assumption_is_unverified"]
    pm = rep["primary_metrics"]
    assert pm["registrations"] == 2 and pm["completed_listings"] == 2
    assert pm["listing_completion_rate"] == 1.0


def test_rates_none_when_no_data(db):
    rep = reports.funnel_report(db)
    assert rep["primary_metrics"]["registration_rate_of_contacted"] is None


def test_milestones_and_separate_metrics(db):
    r = reports.milestone_report(db)
    assert r["vendor_listings"] == 3 and r["next_milestone"] == 100
    assert r["nonprofit_registrations"] is None
    db.record_metric("nonprofit_registrations", 12)
    assert reports.milestone_report(db, listings=260)["next_milestone"] == 500
    assert reports.milestone_report(db)["nonprofit_registrations"] == 12


def test_coverage_finds_gaps(db):
    c = reports.coverage(db)
    assert c["empty_categories"] == ["Grant Writing"]
    assert c["recruitment_targets"][0]["category"] == "Grant Writing"


def test_draft_requires_sourced_fact(db):
    p, _ = db.add("Bare", website="https://bare.org", category="Training")
    with pytest.raises(ValueError):
        drafts.vendor_invitation(db, p.id)


def test_draft_is_unsent_and_uses_only_sourced_facts(db):
    p = qualified(db)
    d = drafts.vendor_invitation(db, p.id)
    assert "capital campaigns" in d.body and "https://acme.org/about" in d.body
    assert "NOT SENT" in d.banner and not d.ready_to_send
    assert "{{FOUNDING_OFFER_TERMS}}" in d.unresolved and "{{POSTAL_ADDRESS}}" in d.unresolved
    for bad in ("CFRE", "award", "keynote"):
        assert bad.lower() not in d.body.lower()


def test_nonprofit_draft_and_wrong_type(db):
    n, _ = db.add("Help Org", "nonprofit")
    db.add_source(n.id, "https://help.org", "Help Org runs a youth literacy program")
    assert "literacy" in drafts.nonprofit_outreach(db, n.id).body
    with pytest.raises(ValueError):
        drafts.vendor_invitation(db, n.id)


def test_engagement_templates_and_credibility_sources():
    assert len(drafts.ENGAGEMENT) == 9
    assert "{{TRIAL_END_DATE}}" in drafts.engagement_draft("trial_expiry_notice").unresolved
    assert "unless you choose" in drafts.engagement_draft("trial_expiry_notice").body
    assert all(c["source"].startswith("https://") and c["status"] for c in drafts.CREDIBILITY)
    with pytest.raises(ValueError):
        drafts.engagement_draft("nope")


def test_cli_roundtrip(tmp_path, capsys):
    db = str(tmp_path / "l.db")
    assert main(["--db", db, "add", "Zed Co", "--website", "https://zed.com", "--category", "Training"]) == 0
    assert main(["--db", db, "add", "Zed Co", "--website", "https://zed.com"]) == 0
    assert "duplicate" in capsys.readouterr().out
    assert main(["--db", db, "move", "1", "approved", "--by", "Chris"]) == 1
    assert main(["--db", db, "report"]) == 0


def test_add_months_clamps():
    from altrulist.letitia.funnel import add_months
    assert add_months("2027-08-31", 6) == "2028-02-29"
    assert add_months("2026-08-31", 6) == "2027-02-28"
    assert add_months("2026-12-15", 6) == "2027-06-15"
