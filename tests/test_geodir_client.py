import json

import pytest

from altrulist.common import SafetyError, load_settings
from altrulist.wordpress import GeoDirClient, GeoDirError, HttpResponse, TransportError
from tests.conftest import ROWS, FakeApi, row


def test_client_is_gated_by_live_flag_and_shutdown():
    with pytest.raises(SafetyError):
        GeoDirClient(load_settings({}, dotenv_path=None), "https://example.test")
    off = load_settings({"ALTRULIST_LIVE_INTEGRATIONS": "1", "ALTRULIST_EMERGENCY_SHUTDOWN": "1"},
                        dotenv_path=None)
    with pytest.raises(SafetyError):
        GeoDirClient(off, "https://example.test")


def test_rejects_non_https(live_settings):
    with pytest.raises(ValueError):
        GeoDirClient(live_settings, "http://example.test")


def test_fetches_and_skips_unpublished(make_client):
    client, _, _ = make_client()
    ids = [x.id for x in client.fetch_listings()]
    assert ids == [1, 2, 3, 4, 5, 6, 8] and 7 not in ids


def test_requests_are_get_only_whitelisted_fields(make_client):
    client, api, _ = make_client()
    client.fetch_snapshot()
    for url in api.calls:
        assert "/wp-json/geodir/v2/" in url
        fields = url.split("_fields=")[1].split("&")[0].split(",")
        assert not {"email", "phone", "contact_name", "author", "linkedin"} & set(fields)


def test_pagination_follows_pages_and_stops_at_last(make_client):
    p1 = [row(i, f"V{i}", ["Design"]) for i in range(1, 4)]
    p2 = [row(i, f"V{i}", ["Design"]) for i in range(4, 6)]
    client, api, _ = make_client(FakeApi([p1, p2]), per_page=3)
    assert [x.id for x in client.fetch_listings()] == [1, 2, 3, 4, 5]
    assert sum("listings?" in u and "categories" not in u for u in api.calls) == 2


def test_pagination_stops_on_400_past_end(make_client):
    full = [row(i, f"V{i}", ["Design"]) for i in range(1, 4)]
    api = FakeApi([full])  # page 2 -> HTTP 400 like WordPress
    client, _, _ = make_client(api, per_page=3)
    assert len(client.fetch_listings()) == 3
    assert len(api.calls) <= 2


def test_duplicates_are_removed(make_client):
    dup = [ROWS[0], ROWS[0], ROWS[1], ROWS[0]]
    client, _, _ = make_client(FakeApi([dup]))
    assert [x.id for x in client.fetch_listings()] == [1, 2]


def test_duplicate_only_page_terminates(make_client):
    p = [row(1, "A", ["Design"]), row(2, "B", ["Design"])]
    client, api, _ = make_client(FakeApi([p, p, p, p]), per_page=2)
    assert len(client.fetch_listings()) == 2
    assert len(api.calls) == 2  # page 2 added nothing new -> stop


def test_rate_limit_spaces_every_request(make_client):
    client, api, clock = make_client(FakeApi([ROWS]), min_interval=10.0)
    client.fetch_snapshot()
    assert len(api.calls) >= 2
    assert all(abs(s - 10.0) < 1e-9 for s in clock.sleeps)
    assert len(clock.sleeps) == len(api.calls) - 1


def test_timeout_then_success_is_retried_with_backoff(make_client):
    def flaky(url, n):
        if n == 1:
            raise TransportError("timeout")
    client, _, clock = make_client(FakeApi(fail_with=flaky))
    assert len(client.fetch_listings()) == 7
    assert any(s >= 2.0 for s in clock.sleeps)


def test_server_errors_exhaust_retries_and_raise(make_client):
    client, api, _ = make_client(FakeApi(fail_with=lambda u, n: HttpResponse(503, {}, b"")),
                                 max_retries=2)
    with pytest.raises(GeoDirError):
        client.fetch_snapshot()
    assert len(api.calls) == 3


def test_client_errors_are_not_retried(make_client):
    client, api, _ = make_client(FakeApi(fail_with=lambda u, n: HttpResponse(403, {}, b"")))
    with pytest.raises(GeoDirError):
        client.fetch_listings()
    assert len(api.calls) == 1


def test_429_honours_retry_after(make_client):
    def limited(url, n):
        if n == 1:
            return HttpResponse(429, {"retry-after": "7"}, b"")
    client, _, clock = make_client(FakeApi(fail_with=limited))
    client.fetch_listings()
    assert 7 in clock.sleeps


@pytest.mark.parametrize("body", [b"<html>nope</html>", b'{"not":"a list"}', b"\xff\xfe"])
def test_bad_payloads_raise_cleanly(make_client, body):
    client, _, _ = make_client(FakeApi(fail_with=lambda u, n: HttpResponse(200, {}, body)))
    with pytest.raises(GeoDirError):
        client.fetch_listings()


def test_oversized_response_rejected(make_client):
    big = b"[" + b"1," * 3_000_000 + b"1]"
    client, _, _ = make_client(FakeApi(fail_with=lambda u, n: HttpResponse(200, {}, big)))
    with pytest.raises(GeoDirError):
        client.fetch_listings()


def test_malformed_rows_are_skipped_not_fatal(make_client):
    rows = [{"id": "x"}, {"nope": 1}, "string", row(1, "Good", ["Design"]),
            row(2, "", ["Design"])]
    client, _, _ = make_client(FakeApi([rows]))
    assert [x.name for x in client.fetch_listings()] == ["Good"]


def test_html_entities_and_markup_cleaned(make_client):
    r = row(1, "Smith &amp; Co", ["Design"], desc="<b>Great</b> work &amp; more")
    client, _, _ = make_client(FakeApi([[r]]))
    x = client.fetch_listings()[0]
    assert x.name == "Smith & Co" and x.description == "Great work & more"
    assert json.dumps(x.to_dict()).count("<") == 0


def test_private_address_placeholder_is_treated_as_empty(make_client):
    r = row(1, "Hidden HQ", ["Design"], city="Private Address", region="Private Address")
    client, _, _ = make_client(FakeApi([[r]]))
    x = client.fetch_listings()[0]
    assert x.city == "" and x.region == "" and x.location == ""
