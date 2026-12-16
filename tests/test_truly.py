from altrulist.common import SafetyError, load_settings
from altrulist.truly import AnthropicLLM, MockLLM, Truly, validate_prose


class SpyLLM:
    def __init__(self, text=None):
        self.calls = 0
        self.text = text

    def reply(self, msg, matches):
        self.calls += 1
        return self.text if self.text is not None else MockLLM().reply(msg, matches)


def test_recommendation_is_grounded_in_directory(index):
    r = Truly(index, MockLLM()).ask("I need grant writing help in Ohio")
    assert r.status == "ok" and r.prose_grounded
    assert "Bright Grants LLC" in r.text and "Bright Grants LLC" in r.cards
    assert "https://example.test/l/1/" in r.cards
    assert all(m.listing.id in {x.id for x in index.snapshot.listings} for m in r.matches)


def test_no_results_skips_the_model_entirely(index):
    spy = SpyLLM()
    r = Truly(index, spy).ask("quantum spaceship refueling")
    assert spy.calls == 0 and r.matches == () and r.cards == ""
    assert "No listed AltruList providers" in r.text


def test_empty_category_message(index):
    spy = SpyLLM()
    r = Truly(index, spy).ask("I need a photographer")
    assert spy.calls == 0 and r.status == "empty_category" and "Photography" in r.text


def test_model_inventing_a_vendor_is_rejected(index):
    t = Truly(index, SpyLLM("Try Acme Fundraising Wizards, they are great: {{listing:1}}"))
    r = t.ask("grant writing")
    assert not r.prose_grounded and "Acme" not in r.text  # fabricated name -> safe template
    assert "Bright Grants LLC" in r.cards


def test_model_naming_an_unmatched_real_listing_is_rejected(index):
    t = Truly(index, SpyLLM("Also consider Lakeside Legal Group for this. {{listing:1}}"))
    r = t.ask("grant writing")
    assert not r.prose_grounded and "Lakeside" not in r.text
    assert r.notes


def test_model_unknown_placeholder_rejected(index):
    r = Truly(index, SpyLLM("Use {{listing:9999}}")).ask("grant writing")
    assert not r.prose_grounded


def test_model_cannot_add_links_emails_phones(index):
    for bad in ("See https://evil.test {{listing:1}}", "Mail me bob@evil.test {{listing:1}}",
                "Call 555-123-4567 {{listing:1}}", "Go to www.evil.test {{listing:1}}"):
        r = Truly(index, SpyLLM(bad)).ask("grant writing")
        assert not r.prose_grounded and "evil" not in r.text


def test_validate_prose_accepts_good_text(index):
    m = index.search("grant writing").matches
    out = validate_prose("Best: {{listing:1}}.", m, [x.name for x in index.snapshot.listings])
    assert out == "Best: Bright Grants LLC."


def test_conversation_history_recorded(index):
    t = Truly(index, MockLLM())
    t.ask("legal help")
    t.ask("design help")
    assert [h[0] for h in t.history] == ["user", "truly", "user", "truly"]


def test_anthropic_backend_is_gated_and_unimplemented():
    import pytest
    with pytest.raises(SafetyError):
        AnthropicLLM(load_settings({}, dotenv_path=None))
