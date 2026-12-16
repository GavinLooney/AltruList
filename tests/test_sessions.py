import pytest

from altrulist.truly import EventLog, SessionConfig, SessionStore, Truly
from altrulist.truly.session import SESSION_ID_RE
from tests.conftest import TODAY


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make(convo_index, **cfg):
    clock = Clock()
    store = SessionStore(SessionConfig(**cfg), clock=clock)
    return Truly(convo_index, store=store, events=EventLog(), today=TODAY), clock


def test_sessions_do_not_leak_between_users(convo_index):
    t, _ = make(convo_index)
    a, b = t.start_session(), t.start_session()
    t.handle(a, "I need a grant writer in Ohio")
    t.handle(b, "we need a lawyer in Texas")
    ra = t.handle(a, "what do you remember about me?")
    rb = t.handle(b, "what do you remember about me?")
    assert "Grant Writing" in ra.text and "Ohio" in ra.text and "Texas" not in ra.text
    assert "Legal Services" in rb.text and "Texas" in rb.text and "Ohio" not in rb.text


def test_followup_in_one_session_unaffected_by_other(convo_index):
    t, _ = make(convo_index)
    a, b = t.start_session(), t.start_session()
    t.handle(a, "grant writer in Ohio")
    t.handle(b, "website design in Oregon")
    r = t.handle(a, "tell me more about the first one")
    assert r.kind == "detail" and "WebForGood" not in r.text
    r = t.handle(b, "tell me more about the first one")
    assert "WebForGood" in r.text


def test_session_ids_are_unguessable_and_validated(convo_index):
    t, _ = make(convo_index)
    ids = {t.start_session() for _ in range(50)}
    assert len(ids) == 50 and all(SESSION_ID_RE.match(i) for i in ids)
    for bad in ("", "abc", None, 5, "x" * 43, "../../etc/passwd", "a" * 44):
        assert t.handle(bad, "hello").kind == "session_expired"


def test_unknown_and_expired_ids_look_identical(convo_index):
    t, clock = make(convo_index, idle_ttl_s=60)
    sid = t.start_session()
    clock.t += 61
    expired = t.handle(sid, "hello")
    unknown = t.handle("A" * 43, "hello")
    assert expired.kind == unknown.kind == "session_expired" and expired.text == unknown.text


def test_idle_expiry_and_activity_extends_life(convo_index):
    t, clock = make(convo_index, idle_ttl_s=100, max_lifetime_s=10_000)
    sid = t.start_session()
    for _ in range(5):
        clock.t += 90
        assert t.handle(sid, "hello").kind == "greeting"
    clock.t += 101
    assert t.handle(sid, "hello").kind == "session_expired"


def test_absolute_lifetime_cap(convo_index):
    t, clock = make(convo_index, idle_ttl_s=100, max_lifetime_s=250)
    sid = t.start_session()
    for _ in range(2):
        clock.t += 90
        t.handle(sid, "hello")
    clock.t += 90
    assert t.handle(sid, "hello").kind == "session_expired"


def test_expired_session_state_is_gone(convo_index):
    t, clock = make(convo_index, idle_ttl_s=10)
    sid = t.start_session()
    t.handle(sid, "grant writer in Ohio")
    clock.t += 11
    assert t.store.purge_expired() == 1 and len(t.store) == 0


def test_turn_cap_and_rate_limit(convo_index):
    t, clock = make(convo_index, max_turns=3, max_messages_per_minute=2)
    sid = t.start_session()
    t.handle(sid, "hello")
    t.handle(sid, "hello")
    assert t.handle(sid, "hello").kind == "rate_limited"
    clock.t += 61
    assert t.handle(sid, "hello").kind == "greeting"
    clock.t += 61
    assert t.handle(sid, "hello").kind == "session_limit"


def test_max_sessions_evicts_most_idle(convo_index):
    t, clock = make(convo_index, max_sessions=3)
    first = t.start_session()
    for _ in range(3):
        clock.t += 1
        t.start_session()
    assert len(t.store) == 3 and t.handle(first, "hello").kind == "session_expired"


def test_forget_clears_state_and_end_session_deletes(convo_index):
    t, _ = make(convo_index)
    sid = t.start_session()
    t.handle(sid, "grant writer in Ohio")
    assert t.handle(sid, "delete my data").kind == "reset"
    assert t.store.get(sid).needs.is_empty and t.store.get(sid).last_results == []
    assert t.end_session(sid) and t.handle(sid, "hi").kind == "session_expired"


def test_no_raw_text_is_stored_in_session(convo_index):
    t, _ = make(convo_index)
    sid = t.start_session()
    t.handle(sid, "my email is jane.doe@example.org and I need a grant writer in Ohio")
    dump = repr(vars(t.store.get(sid)))
    assert "jane" not in dump and "email is" not in dump


def test_feedback_only_for_listings_shown_in_that_session(convo_index):
    t, _ = make(convo_index)
    a, b = t.start_session(), t.start_session()
    t.handle(a, "grant writer in Ohio")
    shown = t.store.get(a).last_results[0]
    assert t.feedback(a, shown, True)
    assert not t.feedback(b, shown, True)  # other session never saw it
    assert not t.feedback(a, 99999, False)
    assert t.events.feedback_summary()["total"] == 1


def test_invalid_input_does_not_consume_a_turn(convo_index):
    t, _ = make(convo_index)
    sid = t.start_session()
    t.handle(sid, "")
    assert t.store.get(sid).turns == 0
    with pytest.raises(ValueError):
        t.events.record("demand", category="x", region="y", reason="bogus")
