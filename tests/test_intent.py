"""Conversation intent: goal vs budget, preserved service intent, qualification gate, regions.

The first test is the exact conversation that failed in manual testing (Phase 3D).
"""

from __future__ import annotations

import pytest

from altrulist.directory import DirectoryIndex, SnapshotCache
from altrulist.truly import EventLog, Truly
from altrulist.truly.nlu import parse_money
from altrulist.truly.taxonomy import FAMILIES

T1 = "We are a small nonprofit looking to raise $1 million. Can you help us find the right consultant?"
T2 = "We're located in Southern California and have a budget of $10,000."
FUND_CORE = set(FAMILIES["fundraising"].core)
FUND_ALL = FUND_CORE | set(FAMILIES["fundraising"].related)
GENERIC = {"raise", "you", "right", "consultant", "located", "fit"}


def _fundraising_ok(r, *, allow_related=True):
    assert r.recommendations, r.text
    for rec in r.recommendations:
        cats = set(rec.listing.categories)
        assert cats & (FUND_ALL if allow_related else FUND_CORE), rec.listing.name
    return r


def check_failed_conversation(t):
    r1 = t.ask(T1)
    _fundraising_ok(r1, allow_related=False)
    n = r1.needs
    assert n["intent"] == "fundraising consulting"
    assert n["goal"] == "raise $1,000,000" and n["budget"] is None  # goal is NOT a budget
    assert n["organization_size"] == "small"
    assert not GENERIC & set(n["keywords"])
    r2 = t.ask(T2)
    _fundraising_ok(r2)
    n = r2.needs
    assert n["intent"] == "fundraising consulting"  # primary intent preserved
    assert n["budget"] == "about $10,000" and n["goal"] == "raise $1,000,000"
    assert n["locations"] == ["Southern California"]
    assert not GENERIC & set(n["keywords"])
    text = n["text"]
    assert "small nonprofit" in text and "fundraising consulting" in text
    assert "$1,000,000" in text and "$10,000" in text and "Southern California" in text
    assert "raise, you" not in text
    for rec in r2.recommendations:
        assert not any("generic" in x for x in rec.reasons)
        assert "profile mentions raise" not in " ".join(rec.reasons).lower()
    # budget is never assumed to fit
    assert all(any("whether it fits your budget" in x or "budget" in x for x in rec.limitations)
               for rec in r2.recommendations)
    return r1, r2


def test_failed_fundraising_conversation_synthetic(convo_index):
    check_failed_conversation(Truly(convo_index, events=EventLog()))


def _real_index():
    snap = SnapshotCache().load()
    if snap is None:
        pytest.skip("no cached real directory snapshot")
    return DirectoryIndex(snap)


def test_failed_fundraising_conversation_real_data():
    r1, r2 = check_failed_conversation(Truly(_real_index(), events=EventLog()))
    names = [r.listing.name for r in r1.recommendations + r2.recommendations]
    assert "KidGlov" not in names and "Clearwing Marketing" not in names


def test_real_data_socal_vendor_ranks_for_region():
    t = Truly(_real_index(), events=EventLog())
    t.ask(T1)
    r = t.ask(T2)
    top = r.recommendations[0]
    assert top.location_match == "local"


# ---------------- goal vs budget ----------------
@pytest.mark.parametrize("text,goal,budget", [
    ("we want to raise $1 million", 1_000_000, None),
    ("our goal is $250,000 this year", 250_000, None),
    ("we have a budget of $10,000", None, 10_000),
    ("budget 5000", None, 5000),
    ("I have a budget of 5000", None, 5000),
    ("we can spend $8k on a consultant", None, 8000),
    ("raise $2 million with a consulting budget of $15,000", 2_000_000, 15_000),
    ("budget is $15,000 and we need to raise $2M", 2_000_000, 15_000),
    ("we need $50,000 for the campaign", None, 50_000),
    ("about 3000 dollars", None, 3000),
])
def test_parse_money(text, goal, budget):
    g, b = parse_money(text)
    assert (g.amount_usd if g else None) == goal
    assert (b.amount_usd if b else None) == budget


def test_budget_never_assumed_to_fit(truly):
    r = truly.ask("I need a grant writer, budget $500")
    assert r.recommendations
    for rec in r.recommendations:
        assert any("can't tell whether it fits your budget" in x for x in rec.limitations)
        assert not any(f.name == "budget" and f.value is not None for f in rec.factors)


# ---------------- intent persistence and topic change ----------------
def test_location_and_size_refine_do_not_change_service(truly):
    truly.ask("We need help raising money for a capital campaign")
    for msg in ("we're in Ohio", "we are a small organization", "preferably someone local"):
        r = truly.ask(msg)
        assert r.needs["intent"] == "fundraising consulting", msg
        assert r.recommendations, msg


def test_topic_change_replaces_intent_and_drops_old_goal_budget(truly):
    truly.ask(T1)
    truly.ask(T2)
    r = truly.ask("Actually, we need a new website instead")
    assert r.needs["intent"] is None and "Website Design and Development" in r.needs["services"]
    assert r.needs["goal"] is None and r.needs["budget"] is None
    assert r.needs["locations"] == ["Southern California"]  # place and size carry over
    assert r.needs["organization_size"] == "small"
    for rec in r.recommendations:
        assert "Website Design and Development" in rec.listing.categories


def test_same_topic_restated_keeps_context(truly):
    truly.ask(T1)
    truly.ask(T2)
    r = truly.ask("we need a fundraising consultant")
    assert r.needs["budget"] == "about $10,000"


def test_unrelated_vendor_never_added_to_fill_results(truly):
    r = truly.ask("We want to raise $500,000 for our new building")
    for rec in r.recommendations:
        assert set(rec.listing.categories) & FUND_ALL
    names = " ".join(x.listing.name for x in r.recommendations)
    assert "Pixel" not in names  # design studio never qualifies


def test_generic_words_do_not_rank_vendors(truly):
    r = truly.ask("Can you help us find the right consultant who fits us?")
    assert not r.recommendations or r.kind in {"clarify", "find"}
    if r.kind == "find":
        pytest.fail("generic words alone must not produce a recommendation list")


def test_clarifying_question_when_location_budget_missing(truly):
    r = truly.ask(T1)
    assert "To narrow this down" in r.text
    assert "budget" in r.text.lower() and "located" in r.text.lower()
    r2 = truly.ask(T2)
    assert "To narrow this down" not in r2.text  # asked once


def test_goal_not_treated_as_budget_in_followup_note(truly):
    r = truly.ask(T1)
    assert "not as a budget" in r.text


def test_natural_summary_has_no_keyword_dump(truly):
    truly.ask("We are a food bank in Ohio looking for a grant writer")
    r = truly.ask("what do you remember about me?")
    assert "Other topics" not in r.text
    assert "Here is what I understand so far:" in r.text
    assert "grant writ" in r.text.lower() and "Ohio" in r.text


def test_regions_match_vendor_service_areas(convo_index):
    places, _ = convo_index.extract_locations("somewhere in Southern California or the Midwest")
    assert "southern california" in places and "midwest" in places


def test_specialty_hits_shown_with_evidence(truly):
    r = truly.ask("We need help with a capital campaign to raise $2 million")
    top = r.recommendations[0]
    assert "capital campaigns" in top.specialty_hits or top.qualification == "core"
