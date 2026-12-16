"""Shared fixtures: a fake directory API with deliberately hostile (privacy-sensitive) data."""

from __future__ import annotations

import json
import re

import pytest

from altrulist.common import load_settings
from altrulist.directory import DirectoryIndex
from altrulist.wordpress import GeoDirClient, HttpResponse


def row(i, title, cats, city="", region="", sa="", desc="", status="publish", **extra):
    """Raw API row (including the private data the real API leaks and we must never keep)."""
    base = {
        "id": i, "title": {"raw": title, "rendered": title}, "link": f"https://example.test/l/{i}/",
        "status": status, "content": {"raw": desc, "rendered": f"<p>{desc}</p>"},
        "post_category": [{"id": n, "name": c, "slug": c.lower()} for n, c in enumerate(cats)],
        "city": city, "region": region, "country": "United States", "service_area": sa,
        "website": f"https://vendor{i}.example.test", "modified": "2026-01-01T00:00:00",
        # data the real API leaks and we must never keep:
        "email": f"owner{i}@vendor{i}.example.test", "phone": "(555) 123-4567",
        "contact_name": f"Person {i}", "linkedin": f"https://linkedin.example/in/p{i}",
        "author": 52, "_links": {"author": [{"href": "https://example.test/wp-json/wp/v2/users/52"}]},
    }
    base.update(extra)
    base.setdefault("package_id", "1")
    base.setdefault("featured", False)
    return base


ROWS = [
    row(1, "Bright Grants LLC", ["Grant Writing", "Development Writing"], "Columbus", "Ohio",
        "Ohio, Michigan", "We write winning grant proposals for human service nonprofits. "
        "Reach us at hello@brightgrants.example.test or 614-555-0199."),
    row(2, "Lakeside Legal Group", ["Legal Services"], "Cleveland", "Ohio", "Nationwide",
        "Attorneys advising nonprofits on governance, bylaws and compliance."),
    row(3, "Pixel & Press Studio", ["Design", "Communications and Marketing"], "Austin", "Texas",
        "Texas", "Brand identity, logos and annual report design for charities."),
    row(4, "Donor Insight Analytics", ["Analytics", "Wealth Screening"], "Boston",
        "Massachusetts", "Nationwide", "Predictive donor analytics and wealth screening."),
    row(5, "Capital Campaign Partners", ["Campaign Management", "Feasibility and Planning Studies"],
        "Denver", "Colorado", "Colorado, Wyoming", "Capital campaign counsel and feasibility studies."),
    row(6, "WebForGood", ["Website Design and Development"], "Portland", "Oregon", "Remote",
        "WordPress websites and online donation pages for nonprofits."),
    row(7, "Hidden Draft Co", ["Legal Services"], "Miami", "Florida", "Florida",
        "Should never appear.", status="draft"),
    row(8, "Interim Leaders Inc", ["Interim Development Support", "Executive Search"],
        "Seattle", "Washington", "Pacific Northwest", "Interim development directors and executive search."),
]


class FakeApi:
    """Transport double. Pages are served from ``pages``; every call is recorded."""

    def __init__(self, listing_pages=None, categories=None, fail_with=None):
        self.calls: list[str] = []
        self.listing_pages = listing_pages if listing_pages is not None else [ROWS]
        self.categories = categories if categories is not None else [
            {"id": 100 + n, "name": n_, "slug": n_.lower()} for n, n_ in enumerate(
                ["Grant Writing", "Development Writing", "Legal Services", "Design",
                 "Communications and Marketing", "Analytics", "Wealth Screening",
                 "Campaign Management", "Feasibility and Planning Studies",
                 "Website Design and Development", "Interim Development Support",
                 "Executive Search", "Photography", "Auctions"])]
        self.fail_with = fail_with  # callable(url, call_no) -> HttpResponse | raises

    def __call__(self, url: str, timeout: float) -> HttpResponse:
        self.calls.append(url)
        if self.fail_with:
            out = self.fail_with(url, len(self.calls))
            if out is not None:
                return out
        if "/listings/categories" in url:
            data, total = self.categories, 1
        else:
            page = int(re.search(r"[?&]page=(\d+)", url).group(1))
            if page > len(self.listing_pages):
                return HttpResponse(400, {}, b'{"code":"rest_post_invalid_page_number"}')
            data, total = self.listing_pages[page - 1], len(self.listing_pages)
        return HttpResponse(200, {"x-wp-totalpages": str(total)}, json.dumps(data).encode())


class FakeClock:
    def __init__(self):
        self.t = 0.0
        self.sleeps: list[float] = []

    def now(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


@pytest.fixture
def live_settings():
    return load_settings({"ALTRULIST_LIVE_INTEGRATIONS": "true"}, dotenv_path=None)


@pytest.fixture
def make_client(live_settings):
    def _make(api=None, **kw):
        api = api or FakeApi()
        clock = FakeClock()
        kw.setdefault("min_interval", 10.0)
        client = GeoDirClient(live_settings, "https://example.test", transport=api,
                              clock=clock.now, sleep=clock.sleep, **kw)
        return client, api, clock
    return _make


@pytest.fixture
def snapshot(make_client):
    client, _, _ = make_client()
    return client.fetch_snapshot()


@pytest.fixture
def index(snapshot):
    return DirectoryIndex(snapshot)


TODAY = __import__("datetime").date(2026, 12, 16)


@pytest.fixture(scope="session")
def convo_snapshot():
    from tests.convo_data import ALL_ROWS, FULL_CATEGORIES
    s = load_settings({"ALTRULIST_LIVE_INTEGRATIONS": "true"}, dotenv_path=None)
    clock = FakeClock()
    api = FakeApi([ALL_ROWS], categories=FULL_CATEGORIES)
    return GeoDirClient(s, "https://example.test", transport=api, clock=clock.now,
                        sleep=clock.sleep).fetch_snapshot()


@pytest.fixture
def convo_index(convo_snapshot):
    return DirectoryIndex(convo_snapshot)


@pytest.fixture
def truly(convo_index):
    from altrulist.truly import EventLog, Truly
    return Truly(convo_index, events=EventLog(), today=TODAY)
