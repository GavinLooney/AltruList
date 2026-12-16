import pytest

from altrulist.directory import DirectoryIndex, Snapshot


def top(index, q, n=1):
    r = index.search(q)
    assert r.status == "ok", (q, r)
    return [m.listing.name for m in r.matches[:n]]


@pytest.mark.parametrize("query,expected", [
    ("we need a grant writer", "Bright Grants LLC"),
    ("looking for an attorney to review our bylaws", "Lakeside Legal Group"),
    ("logo and brand design", "Pixel & Press Studio"),
    ("wealth screening for major donors", "Donor Insight Analytics"),
    ("capital campaign feasibility study", "Capital Campaign Partners"),
    ("new WordPress website with donation page", "WebForGood"),
    ("interim development director", "Interim Leaders Inc"),
    ("executive search for our new CEO", "Interim Leaders Inc"),
])
def test_relevant_vendor_ranks_first(index, query, expected):
    assert top(index, query) == [expected]


def test_company_name_search(index):
    assert top(index, "WebForGood") == ["WebForGood"]
    assert top(index, "lakeside legal") == ["Lakeside Legal Group"]


def test_description_keyword_search(index):
    assert "Bright Grants LLC" in top(index, "human service proposals", n=3)


def test_category_name_search(index):
    assert top(index, "Legal Services") == ["Lakeside Legal Group"]


def test_stemming_matches_word_forms(index):
    assert top(index, "fundraising consultants for grants") [0] == "Bright Grants LLC"
    assert top(index, "designers") == ["Pixel & Press Studio"]


def test_location_boosts_local_vendors(index):
    r = index.search("grant writing in Ohio")
    assert r.requested_locations == ("ohio",)
    assert r.matches[0].listing.name == "Bright Grants LLC"
    assert r.matches[0].location_match == "local"


def test_location_changes_ranking_between_equal_topics(index):
    ohio = index.search("legal or design help in Ohio")
    texas = index.search("legal or design help in Texas")
    assert ohio.matches[0].listing.name == "Lakeside Legal Group"
    assert texas.matches[0].listing.name == "Pixel & Press Studio"


def test_state_abbreviation_and_city(index):
    assert index.search("grant writer in OH").matches[0].location_match == "local"
    assert index.search("website help Portland").matches[0].location_match == "local"


def test_out_of_area_vendor_is_flagged_not_hidden(index):
    r = index.search("grant writing in Texas")
    assert r.matches[0].listing.name == "Bright Grants LLC"
    assert r.matches[0].location_match is None


def test_nationwide_vendor_counts_as_nationwide(index):
    r = index.search("legal help in Texas")
    assert r.matches[0].location_match == "nationwide"


def test_location_only_query_lists_vendors_in_that_place(index):
    names = {m.listing.name for m in index.search("anyone in Colorado").matches}
    assert "Capital Campaign Partners" in names
    assert "Hidden Draft Co" not in names


def test_unpublished_never_returned(index):
    assert all(m.listing.id != 7 for q in ("legal", "Florida", "should never appear")
               for m in index.search(q).matches)


def test_empty_category_is_reported(index):
    r = index.search("we need a photographer")
    assert r.status == "empty_category" and r.empty_categories == ("Photography",)
    assert not r.matches and "Photography" in r.message
    r2 = index.search("auctions")
    assert r2.status == "empty_category"


def test_no_match_returns_nothing(index):
    r = index.search("quantum spaceship refueling")
    assert r.status == "no_match" and r.matches == ()


@pytest.mark.parametrize("q", ["", "   ", "the and of", "!!!"])
def test_empty_or_stopword_queries(index, q):
    assert index.search(q).status == "empty_query"


def test_limit_respected_and_deterministic(index):
    a = index.search("nonprofit help", limit=2)
    b = index.search("nonprofit help", limit=2)
    assert len(a.matches) <= 2 and a == b


def test_results_only_come_from_snapshot(index, snapshot):
    ids = {x.id for x in snapshot.listings}
    for q in ("grants", "legal", "design", "analytics", "website", "campaign", "interim"):
        assert all(m.listing.id in ids for m in index.search(q, limit=50).matches)


def test_empty_directory_is_safe():
    idx = DirectoryIndex(Snapshot((), (), 0.0))
    assert idx.search("grant writing").status == "no_match"


def _mini(listings, cats):
    from altrulist.directory import Category, Listing
    return DirectoryIndex(Snapshot(
        tuple(Listing(i, n, f"https://x.test/{i}", d, tuple(c)) for i, n, d, c in listings),
        tuple(Category(i, c) for i, c in enumerate(cats)), 0.0))


def test_lone_weak_description_word_is_not_a_recommendation():
    idx = _mini([(1, "Mail Co", "We review mailing lists and print.", ["Mailhouse Services"])],
                ["Legal Services", "Mailhouse Services"])
    r = idx.search("We need a lawyer to review our bylaws")
    assert r.matches == () and r.status == "empty_category"
    assert r.empty_categories == ("Legal Services",)  # 'Services' filler must not block this


def test_two_or_more_description_terms_still_match():
    idx = _mini([(1, "Acme", "Experts in bylaws review and governance.", ["Consulting"])],
                ["Consulting"])
    assert idx.search("review our bylaws").status == "ok"


def test_contractions_do_not_create_junk_terms(index):
    m = index.search("We're a food bank and need a grant writer").matches[0]
    assert "re" not in m.matched_terms and "were" not in m.matched_terms


def test_matched_terms_are_human_readable_not_stems(index):
    m = index.search("new website").matches[0]
    assert "website" in m.matched_terms and "websit" not in m.matched_terms
