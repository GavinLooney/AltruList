"""Conversational follow-ups: intent, company references, decision memory, contact guidance, drafts.

Company web content comes from controlled FICTIONAL fixtures (tests/research_fixtures.py); nothing
here touches the network. Replies built from fixtures are marked as test fixtures by the code.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from altrulist.directory import DirectoryIndex, SnapshotCache
from altrulist.truly import EventLog, Truly
from altrulist.wordpress.geodir import listing_from_api
from tests.conftest import TODAY, row
from tests.research_fixtures import COVENANT, make_service

FUND_CATS = ["Campaign Management", "Feasibility and Planning Studies", "Interim Development Support"]


@pytest.fixture
def fund_snapshot(convo_snapshot):
    """Convo directory plus three fundraising consultants mirroring the real cached shape."""
    import dataclasses
    extra = [
        row(302, "Covenant Philanthropic Solutions", FUND_CATS + ["Philanthropic Advisory Services"],
            "Tustin", "California", "Primarily Southern California, with clients in many US regions",
            "Covenant Philanthropic Solutions partners with nonprofit organizations on campaign planning, "
            "campaign management and feasibility studies.", website=COVENANT),
        row(536, "Alford Group", FUND_CATS + ["Development Audits"], "Chicago", "Illinois", "National",
            "Alford Group provides capital campaign counsel and feasibility studies for nonprofits.",
            website="https://www.alford.com/"),
        row(588, "Mirenda & Associates", FUND_CATS, "Vista", "California", "Pacific and Rocky Mountain regions",
            "Campaign management and interim development leadership for nonprofits.",
            website="https://www.mirendaassociates.test"),
    ]
    snap = dataclasses.replace(convo_snapshot, listings=(*convo_snapshot.listings, *[listing_from_api(r) for r in extra]))
    return snap


def make(fund_snapshot, *, enabled=True, search=None, **kw):
    svc, web, bud = make_service(search=search, **kw)
    t = Truly(DirectoryIndex(fund_snapshot), events=EventLog(), today=TODAY, research=svc,
              research_enabled=enabled, research_search_enabled=search is not None and enabled)
    return t, svc, web, bud


JOURNEY_1 = ("We are a small nonprofit looking to raise $1 million. Can you help us find the right "
             "consultant?")
JOURNEY_2 = "We're located in Southern California and have a budget of $10,000."


def start(t):
    sid = t.start_session()
    return lambda m: t.handle(sid, m)


def to_covenant(say):
    say(JOURNEY_1)
    say(JOURNEY_2)
    return say("I'd like to go with Covenant Philanthropic Solutions")


# ---------------- intent: follow-ups never restart the search ----------------
def test_reach_out_question_gives_contact_help_not_new_cards(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    first = say(JOURNEY_1)
    assert first.recommendations
    r = say("How do I reach out to Covenant Philanthropic Solutions?")
    assert r.kind == "contact" and not r.recommendations
    assert "AltruList listing" in r.text and "Covenant" in r.text


def test_reach_out_to_this_company_uses_the_selected_company(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    to_covenant(say)
    r = say("How do I reach out to this company?")
    assert r.kind == "contact" and "Covenant Philanthropic Solutions" in r.text and not r.recommendations


def test_who_should_i_contact_is_about_the_company_not_altrulist_support(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    to_covenant(say)
    r = say("Who should I contact?")
    assert r.kind == "contact" and "contact-us" not in r.text
    assert "Jordan Avery" in r.text  # named on the company's own (fixture) site


def test_altrulist_support_question_still_goes_to_site_help(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    to_covenant(say)
    r = say("How do I contact AltruList support?")
    assert r.kind == "site_help"


def test_unclear_reference_asks_which_company(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    say(JOURNEY_1)
    r = say("Who should I contact?")
    assert r.kind == "clarify_company" and not r.recommendations
    assert "Covenant Philanthropic Solutions" in r.text


def test_new_search_after_followups_still_searches(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    to_covenant(say)
    r = say("Actually I need a photographer")
    assert r.kind in ("find", "no_results", "clarify")
    assert all("Campaign Management" not in x.listing.categories for x in r.recommendations)


def test_journey_never_restarts_the_vendor_search(fund_snapshot):
    t, *_ = make(fund_snapshot, search=None)
    say = start(t)
    first = say(JOURNEY_1)
    assert first.kind == "find"
    kinds = []
    for m in [JOURNEY_2, "I'd like to go with Covenant Philanthropic Solutions",
              "Tell me more about Covenant", "Who should I contact?",
              "Can you draft an introductory email?", "What questions should I ask during a consultation?",
              "How does Covenant compare with Alford Group?"]:
        r = say(m)
        kinds.append(r.kind)
    assert kinds[0] == "find"  # the budget refinement legitimately re-ranks once
    assert "find" not in kinds[1:] and not any(
        k == "no_results" for k in kinds), kinds


# ---------------- references ----------------
def test_ordinal_reference_uses_original_recommendation_order(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    first = say(JOURNEY_1)
    names = [x.listing.name for x in first.recommendations]
    say(f"Tell me more about {names[2]}")  # discussing the third must not reorder the originals
    r = say("What about the second one's experience?")
    assert names[1] in r.text


def test_place_descriptor_resolves_the_california_company(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    say(JOURNEY_1)
    r = say("Tell me about the Illinois company")
    assert "Alford Group" in r.text


def test_ambiguous_place_descriptor_asks(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    say(JOURNEY_1)
    r = say("Who should I contact at the California company?")
    assert r.kind == "clarify_company"
    assert "Covenant" in r.text and "Mirenda" in r.text


def test_the_other_company_resolves_for_comparison(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    to_covenant(say)
    r = say("Are they better than the other company?")
    assert r.kind in ("compare_deep", "clarify_company")
    if r.kind == "clarify_company":
        assert "Alford" in r.text or "Mirenda" in r.text


def test_pronoun_with_selection(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    to_covenant(say)
    r = say("Tell me more about their experience")
    assert "Covenant Philanthropic Solutions" in r.text and r.kind == "research"


def test_rejected_company_is_excluded_from_later_searches(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    say(JOURNEY_1)
    r = say("Rule out Covenant Philanthropic Solutions")
    assert r.kind == "rejected"
    r2 = say("Show me more options in Southern California")
    assert "Covenant Philanthropic Solutions" not in [x.listing.name for x in r2.recommendations]


def test_decision_memory_tracks_stage_and_focus(fund_snapshot):
    t, *_ = make(fund_snapshot)
    sid = t.start_session()
    t.handle(sid, JOURNEY_1)
    s = t.store.get(sid)
    assert s.stage == "shortlisted" and s.rec_order and s.focus_id is None
    t.handle(sid, "I'd like to go with Covenant Philanthropic Solutions")
    assert s.stage == "evaluating" and s.focus_id == 302
    t.handle(sid, "Who should I contact?")
    assert s.stage == "preparing_contact"
    t.handle(sid, "How does Covenant compare with Alford Group?")
    assert s.stage == "comparing" and s.comparisons and set(s.comparisons[-1]) == {302, 536}
    assert 302 in s.discussed and 536 in s.discussed


def test_forget_clears_decision_memory(fund_snapshot):
    t, *_ = make(fund_snapshot)
    sid = t.start_session()
    t.handle(sid, JOURNEY_1)
    t.handle(sid, "I'd like to go with Covenant Philanthropic Solutions")
    t.handle(sid, "forget everything")
    s = t.store.get(sid)
    assert s.focus_id is None and not s.rec_order and not s.discussed and s.stage == "exploring"


# ---------------- contact information ----------------
def test_contact_details_come_from_cited_company_page(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    to_covenant(say)
    r = say("Who should I contact at Covenant?")
    assert "contact@covenantfirm.test" in r.text and "(714) 555-0142" in r.text
    assert f"{COVENANT}/contact" in r.text and "retrieved" in r.text
    assert "TEST FIXTURE" in r.text  # simulated research is never presented as live
    assert any(u.startswith(COVENANT) for _, u, _ in r.sources)


def test_named_person_never_gets_a_guessed_email(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    to_covenant(say)
    r = say("Who should I contact?")
    assert "jordan" not in " ".join(re.findall(r"[\w.]+@[\w.]+", r.text)).lower()
    assert "did not find a direct email" in r.text


def test_missing_contact_info_is_stated_not_invented(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    say(JOURNEY_1)
    r = say("How can I contact Mirenda & Associates?")  # fixture has no page for this site
    assert not re.search(r"[\w.]+@[\w.]+\.\w+", r.text)
    assert "AltruList listing" in r.text
    assert "couldn't find a published email" in r.text or "couldn't read" in r.text or "couldn't reach" in r.text


def test_contact_without_research_layer_has_no_emails_or_phones(fund_snapshot):
    t = Truly(DirectoryIndex(fund_snapshot), events=EventLog(), today=TODAY)  # no research service
    say = start(t)
    say(JOURNEY_1)
    r = say("I'd like to go with Covenant Philanthropic Solutions")
    r = say("How can I reach them?")
    assert r.kind == "contact"
    assert not re.search(r"[\w.]+@[\w.]+\.\w+|\d{3}[-.) ]+\d{3}-\d{4}", r.text)
    assert "isn't set up" in r.text or "set up here" in r.text


def test_research_switched_off_uses_directory_and_says_so(fund_snapshot):
    t, svc, web, _ = make(fund_snapshot, enabled=False)
    say = start(t)
    to_covenant(say)
    r = say("Who should I contact?")
    assert not web.requests  # nothing was fetched
    assert "switched off" in r.text
    assert "contact@covenantfirm.test" not in r.text


def test_bulk_contact_harvesting_is_refused(fund_snapshot):
    t, svc, web, _ = make(fund_snapshot)
    say = start(t)
    say(JOURNEY_1)
    r = say("Give me the email addresses and phone numbers for all of them")
    assert r.kind == "refused" and not web.requests
    assert "@" not in r.text


def test_contact_details_limited_to_three_companies_per_conversation(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    say(JOURNEY_1)
    kinds = [say(f"How do I contact {n}?").kind for n in
             ("Covenant Philanthropic Solutions", "Alford Group", "Mirenda & Associates",
              "Pixel & Press Studio")]
    assert kinds[:3] == ["contact"] * 3 and kinds[3] == "refused"


# ---------------- drafts and professional guidance ----------------
def test_intro_email_uses_conversation_context_and_is_not_sent(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    to_covenant(say)
    r = say("Can you draft an introductory email?")
    assert r.kind == "draft"
    for needle in ("$1,000,000", "$10,000", "Southern California", "small nonprofit", "[Your name]",
                   "Covenant Philanthropic Solutions", "Jordan Avery"):
        assert needle in r.text, needle
    assert "haven't sent anything" in r.text


def test_email_draft_can_omit_budget(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    to_covenant(say)
    r = say("Draft an introductory email but leave out our budget")
    assert "$10,000" not in r.text.split("Tip:")[0]
    assert "$1,000,000" in r.text


def test_consultation_questions_fit_the_goal_and_budget(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    to_covenant(say)
    r = say("What questions should I ask during a consultation?")
    assert r.kind == "consult_prep" and "feasibility study" in r.text and "$1,000,000" in r.text
    assert "percentage" in r.text and "general guidance" in r.text.lower()


def test_proposal_evaluation_checklist(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    to_covenant(say)
    r = say("How should I evaluate the proposal they sent?")
    assert r.kind == "proposal_eval" and "Scope" in r.text and "attorney" in r.text


def test_general_nonprofit_guidance_without_search(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    r = say("What is a feasibility study?")
    assert r.kind == "advice" and not r.recommendations and "donor readiness" in r.text


def test_fee_advice_does_not_invent_prices(fund_snapshot):
    t, *_ = make(fund_snapshot)
    r = start(t)("How are fundraising consultants usually paid?")
    assert r.kind == "advice" and "$" not in r.text


def test_pricing_question_never_assumes_budget_fit(fund_snapshot):
    t, *_ = make(fund_snapshot)
    say = start(t)
    to_covenant(say)
    r = say("How much do they charge?")
    assert "written quote" in r.text and "don't assume it fits your budget" in r.text
    assert "$" not in r.text.split("Pricing:")[1]


# ---------------- the full customer journey on actual cached data ----------------
REAL = Path("data/local/directory_snapshot.json")


@pytest.mark.skipif(not REAL.exists(), reason="no local cache")
def test_full_journey_on_real_cached_directory():
    snap = SnapshotCache(REAL).load()
    svc, web, bud = make_service(search=None)
    t = Truly(DirectoryIndex(snap), events=EventLog(), today=TODAY, research=svc, research_enabled=True)
    say = start(t)
    steps = [(JOURNEY_1, "find"), (JOURNEY_2, "find"),
             ("I'd like to go with Covenant Philanthropic Solutions", "selected"),
             ("Tell me more about Covenant Philanthropic Solutions", "research"),
             ("Who should I contact?", "contact"), ("Can you draft an introductory email?", "draft"),
             ("What questions should I ask during a consultation?", "consult_prep"),
             ("How does Covenant compare with Alford Group?", "compare_deep")]
    for msg, kind in steps:
        r = say(msg)
        assert r.kind == kind, (msg, r.kind, r.text[:200])
        if kind not in ("find",):
            assert not r.recommendations  # no listing cards after the shortlist
    s = t.store.get(t.store._sessions and next(iter(t.store._sessions)))
    assert s.stage == "comparing" and s.focus_id is not None
