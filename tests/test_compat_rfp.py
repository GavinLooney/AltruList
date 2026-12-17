"""Compatibility assessments, structured comparisons, and the RFP builder (fixtures only)."""

from __future__ import annotations

import re

from altrulist.research.models import INDEPENDENT, OFFICIAL, ResearchFact
from altrulist.truly import rfp as rfpmod
from altrulist.truly.compat import (
    CONFIRMED,
    INCOMPATIBLE,
    POTENTIAL,
    UNKNOWN,
    CompatConfig,
    amounts,
    assess,
    credibility_with_research,
    render_assessment,
)
from altrulist.truly.needs import Budget, Goal, Needs
from altrulist.web.cards import reply_payload
from tests.test_followup import JOURNEY_1, JOURNEY_2, fund_snapshot, make, start, to_covenant  # noqa: F401


def fact(topic, text, st=OFFICIAL, conf="medium", url="https://x.example/p"):
    return ResearchFact(302, topic, text, url, st, "2027-01-01", conf)


def rec_for(t, sid, lid=302):
    return t._rec_for(t.store.get(sid), lid)


# ---------------- compatibility ----------------
def test_assessment_distinguishes_confirmed_potential_incompatible_unknown(fund_snapshot):
    t, *_ = make(fund_snapshot)
    sid = t.start_session()
    t.handle(sid, JOURNEY_1)
    t.handle(sid, JOURNEY_2)
    s = t.store.get(sid)
    c = assess(rec_for(t, sid), s.needs, [fact("pricing", "Our fee starts at $25,000 per project."),
                                          fact("case_studies", "We raised $2.5 million for a clinic.")])
    st = {k.key: k.status for k in c.criteria}
    assert st["services"] == CONFIRMED
    assert st["geography"] in (CONFIRMED, POTENTIAL)
    assert st["budget"] == INCOMPATIBLE  # published $25,000 vs ~$10,000 budget
    assert st["objectives"] == POTENTIAL and st["timeline"] == UNKNOWN and st["verification"] == UNKNOWN
    text = render_assessment(c)
    assert "Mismatch" in text and "Unknown" in text and "not a guarantee" in text


def test_budget_never_assumed_without_published_pricing(fund_snapshot):
    t, *_ = make(fund_snapshot)
    sid = t.start_session()
    t.handle(sid, JOURNEY_1)
    t.handle(sid, JOURNEY_2)
    c = assess(rec_for(t, sid), t.store.get(sid).needs, [])
    b = next(k for k in c.criteria if k.key == "budget")
    assert b.status == UNKNOWN and "can't be judged" in b.detail


def test_large_goal_figures_are_not_mistaken_for_prices():
    assert amounts("raised $2.5 million and $475 million") == [2_500_000, 475_000_000]
    assert amounts("$3k retainer") == [3000]


def test_goal_larger_than_published_results_is_flagged_not_confirmed(fund_snapshot):
    t, *_ = make(fund_snapshot)
    sid = t.start_session()
    t.handle(sid, JOURNEY_1)
    s = t.store.get(sid)
    c = assess(rec_for(t, sid), s.needs, [fact("case_studies", "We raised $250,000 for a school.")])
    o = next(k for k in c.criteria if k.key == "objectives")
    assert o.status == POTENTIAL and "below your" in o.detail


def test_no_reviews_is_unknown_not_negative(fund_snapshot):
    t, *_ = make(fund_snapshot)
    sid = t.start_session()
    t.handle(sid, JOURNEY_1)
    c = assess(rec_for(t, sid), t.store.get(sid).needs, [])
    r = next(k for k in c.criteria if k.key == "reviews")
    assert r.status == UNKNOWN and "not a mark against" in r.detail


def test_score_is_off_by_default_and_transparent_when_enabled(fund_snapshot):
    t, *_ = make(fund_snapshot)
    sid = t.start_session()
    t.handle(sid, JOURNEY_1)
    s, r = t.store.get(sid), rec_for(t, sid)
    assert "coverage" not in assess(r, s.needs, []).summary
    c = assess(r, s.needs, [], config=CompatConfig(show_score=True))
    assert "evidence-weighted coverage" in c.summary and "criteria that could be judged" in c.summary
    heavy = CompatConfig(show_score=True, weights=tuple((k, 5.0 if k == "services" else 1.0)
                                                         for k in ("services", "experience")))
    assert assess(r, s.needs, [], config=heavy).score is not None


def test_credibility_research_never_lifted_by_own_claims_or_opinions(fund_snapshot):
    t, *_ = make(fund_snapshot)
    sid = t.start_session()
    t.handle(sid, JOURNEY_1)
    cred = rec_for(t, sid).credibility
    own = [fact("credentials", "CFRE certified")]
    assert credibility_with_research(cred, own).level == cred.level
    opinions = [fact("reputation", "Great!", "customer_opinion", "low", "https://yelp.test/a")]
    assert credibility_with_research(cred, opinions).level == cred.level
    two = [fact("news", "Guided a campaign", INDEPENDENT, "medium", "https://a.test/x"),
           fact("news", "Listed as member", INDEPENDENT, "medium", "https://b.test/y")]
    out = credibility_with_research(cred, two)
    if cred.level in ("unverified", "insufficient"):
        assert out.level == "limited"
    assert len(out.independent_evidence) > len(cred.independent_evidence)


def test_compat_question_in_conversation(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    to_covenant(say)
    r = say("Is Covenant Philanthropic Solutions a good fit for us?")
    assert r.kind == "compat" and not r.recommendations
    for needle in ("Required services", "Budget", "Unknown", "[AltruList listing]"):
        assert needle in r.text


def test_compat_without_research_still_answers_from_directory(fund_snapshot):
    t, *_ = make(fund_snapshot, enabled=False)
    say = start(t)
    to_covenant(say)
    r = say("How compatible is this company with our needs?")
    assert r.kind == "compat" and "switched off" in r.text


# ---------------- comparisons ----------------
def test_comparison_has_table_criteria_and_does_not_restart_search(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    say(JOURNEY_1)
    say(JOURNEY_2)
    r = say("Compare Covenant Philanthropic Solutions with Alford Group")
    assert r.kind == "compare_deep" and not r.recommendations
    labels = [row["label"] for row in r.table["rows"]]
    assert "Budget" in labels and "Geography" in labels and len(r.table["names"]) == 2
    p = reply_payload(r)
    assert p["compare"]["names"] == r.table["names"] and "cards" not in p
    assert "strengths" in r.text and "still to ask" in r.text


def test_follow_up_on_one_criterion_stays_in_the_comparison(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    say(JOURNEY_1)
    say(JOURNEY_2)
    say("Compare Covenant Philanthropic Solutions with Alford Group")
    r = say("Which one has better geographic fit?")
    assert r.kind == "compare_deep" and not r.recommendations
    assert [row["label"] for row in r.table["rows"]] == ["Geography"]
    r2 = say("How do they compare on budget?")
    assert r2.kind == "compare_deep" and [row["label"] for row in r2.table["rows"]] == ["Budget"]
    assert "Alford" in r2.text and "Covenant" in r2.text


def test_comparison_never_declares_a_winner(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    say(JOURNEY_1)
    r = say("Which is better, Covenant Philanthropic Solutions or Alford Group?")
    assert "can't say one is 'better'" in r.text or r.kind != "compare_deep"


# ---------------- RFP ----------------
def test_rfp_prefills_from_conversation_and_asks_remaining_questions(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    say(JOURNEY_1)
    say(JOURNEY_2)
    r = say("I'd like to create an RFP")
    assert r.kind == "rfp" and r.rfp_ready and "won't send it to anyone" in r.text
    assert "Raise $1,000,000" in r.text and "Budget" in r.text
    assert reply_payload(r)["rfp"]["formats"] == ["md", "html", "txt"]


def test_rfp_full_interview_produces_editable_document_without_sending(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    say(JOURNEY_1)
    say("create an RFP")
    last = say("Hope Harbor")
    n = 0
    while last.kind == "rfp" and "draft RFP" not in last.text and n < 14:
        last = say("skip" if "Budget" in last.text.split("\n")[-1] else "Details to be refined with the board.")
        n += 1
    assert "draft RFP" in last.text and "haven't sent it to anyone" in last.text
    doc = rfpmod.render(t.store.get(t.sid_for_test) if False else next(iter(t.store._sessions.values())).rfp)
    for h in ("Organization Background", "Project Objectives", "Scope of Work", "Required Qualifications", "Budget",
              "Timeline", "Deliverables", "Proposal Submission Requirements", "Evaluation Criteria"):
        assert f"## {h}" in doc
    assert "Hope Harbor" in doc
    assert "Hope Harbor" in doc and "Details to be refined" in doc


def test_rfp_edit_cancel_back_and_show(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    say("write a request for proposals for a feasibility study")
    say("Hope Harbor")
    r = say("change the timeline to 6 months")
    assert "Updated timeline" in r.text
    assert "HOPE HARBOR" in say("show draft").text.upper()
    assert say("back").kind == "rfp"
    assert "stopped the RFP" in say("cancel").text
    after = say("Tell me about Covenant Philanthropic Solutions")
    assert after.kind != "rfp"


def test_rfp_does_not_contact_anyone_or_leave_the_session(fund_snapshot):
    t, svc, web, _ = make(fund_snapshot)
    say = start(t)
    say("create an RFP")
    say("Hope Harbor")
    assert not web.requests
    assert "sent" not in rfpmod.render(next(iter(t.store._sessions.values())).rfp, "txt").lower().replace(
        "not sent to anyone", "").replace("has not been sent", "")


def test_rfp_html_export_is_escaped():
    r = rfpmod.RFP(fields={"org_name": "<script>alert(1)</script>", "background": "a & b"}, title="x")
    out = rfpmod.render(r, "html")
    assert "<script>" not in out and "&lt;script&gt;" in out and "a &amp; b" in out


def test_rfp_store_roundtrip_and_token_validation(tmp_path):
    r = rfpmod.start(Needs(goal=Goal("raise_funds", 100000), budget=Budget("amount", 5000)))
    st = rfpmod.RFPStore(tmp_path)
    tok = st.save(r)
    assert st.load(tok).fields == r.fields
    assert st.load("../etc/passwd") is None and rfpmod.RFPStore(None).save(r) == ""


def test_what_is_an_rfp_is_advice_not_a_builder(fund_snapshot):
    t, *_ = make(fund_snapshot)
    r = start(t)("What is an RFP?")
    assert r.kind != "rfp"
    assert re.search(r"rfp|proposal", r.text, re.IGNORECASE) or r.kind in ("unrelated", "advice")


# ---------------- verified badges ----------------
def test_badge_requires_human_approved_cited_findings_and_advantage_is_bounded(fund_snapshot, tmp_path):
    from altrulist.research import ProposalQueue
    from altrulist.truly import verification as v
    from altrulist.wordpress.geodir import listing_from_api  # noqa: F401
    q = ProposalQueue(tmp_path / "q.json")
    t, svc, *_ = make(fund_snapshot)
    svc.simulated = False
    svc.proposals = q
    from tests.test_research import run
    cov = next(x for x in fund_snapshot.listings if x.id == 302)
    run(svc, cov, "credibility")
    pending = q.pending()
    assert pending and v.badges_from_queue(q) == {}  # nothing before approval
    q.approve(pending[0].id, "Gavin")
    badges = v.badges_from_queue(q)
    assert badges[302].level == "evidence_reviewed" and badges[302].items[0].source_url.startswith("https://")
    assert v.clamp_advantage(5) == v.MAX_ADVANTAGE and v.clamp_advantage(-1) == 0.0
    t.badges, t.verified_advantage = badges, 0.0
    sid = t.start_session()
    base = [r.listing.id for r in t.handle(sid, JOURNEY_1).recommendations]
    sid2 = t.start_session()
    t.verified_advantage = 0.1
    boosted = t.handle(sid2, JOURNEY_1).recommendations
    assert {r.listing.id for r in boosted} == set(base) or 302 in {r.listing.id for r in boosted}
    cov_rec = next((r for r in boosted if r.listing.id == 302), None)
    assert cov_rec is None or any("Evidence reviewed" in x for x in cov_rec.reasons)


# ---- exports and editing --------------------------------------------------------------------
def _rfp_with_text(text="A & B <script>alert(1)</script> (parens) \\ back"):
    from altrulist.truly import rfp as rfpmod
    r = rfpmod.RFP(fields={"org_name": "Helping Hands", "objectives": text}, title="Grant writing services")
    return rfpmod, r


def test_docx_export_is_valid_and_escaped():
    import io
    import zipfile
    from xml.dom import minidom
    rfpmod, r = _rfp_with_text()
    data = rfpmod.render_binary(r, "docx")
    z = zipfile.ZipFile(io.BytesIO(data))
    assert {"[Content_Types].xml", "word/document.xml", "_rels/.rels"} <= set(z.namelist())
    for n in z.namelist():
        minidom.parseString(z.read(n))  # well-formed XML everywhere
    doc = z.read("word/document.xml").decode()
    assert "<script>" not in doc and "&lt;script&gt;" in doc and "Helping Hands" in doc


def test_pdf_export_structure_and_xref_offsets():
    import re
    rfpmod, r = _rfp_with_text("x " * 3000)  # forces multiple pages
    data = rfpmod.render_binary(r, "pdf")
    assert data.startswith(b"%PDF-1.4") and data.rstrip().endswith(b"%%EOF")
    start = int(re.search(rb"startxref\n(\d+)", data).group(1))
    assert data[start:start + 4] == b"xref"
    offs = re.findall(rb"(\d{10}) 00000 n", data)
    for i, o in enumerate(offs, 1):
        assert data[int(o):].startswith(f"{i} 0 obj".encode())
    assert data.count(b"/Type /Page ") >= 2 and b"Helping Hands" in data


def test_rfp_record_is_draft_only():
    rfpmod, r = _rfp_with_text()
    rec = rfpmod.record(r, "acct_1")
    assert rec["status"] == "draft" and rec["published"] is False and rec["distributed_to"] == []
