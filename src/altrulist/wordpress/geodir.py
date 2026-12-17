"""Read-only client for the PUBLIC GeoDirectory REST API (geodir/v2).

Safety/privacy properties (all covered by tests):
- GET only; https only; no credentials are sent or accepted.
- Gated by ``require_live`` (so ALTRULIST_LIVE_INTEGRATIONS and emergency shutdown apply).
- Requests an explicit ``_fields`` whitelist, AND builds models from a whitelist, so email,
  phone, contact name, author/user ids and LinkedIn are never requested and never stored.
- Email addresses and phone numbers that appear inside free-text descriptions are scrubbed.
- Respectful rate limit (default 10 s between requests, matching the site's robots.txt
  Crawl-delay), timeouts, bounded retries with backoff, response size cap, page cap.
"""

from __future__ import annotations

import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from altrulist.common import Settings, require_live
from altrulist.directory.models import Category, Listing, Review, Snapshot

DEFAULT_BASE_URL = "https://altrulist.com"
USER_AGENT = "AltruListTruly/0.1 (read-only directory sync)"
MAX_RESPONSE_BYTES = 5_000_000

# Whitelists: nothing else is requested from the API.
LISTING_FIELDS = ("id", "title", "link", "status", "content", "post_category", "city",
                  "region", "country", "service_area", "website", "modified",
                  "rating", "rating_count")
MAX_DETAIL_CHARS = 1500
CATEGORY_FIELDS = ("id", "name", "slug")

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE_RE = re.compile(r"(?<!\w)(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}(?!\d)")
_TAG_RE = re.compile(r"<[^>]+>")
_BLOCK_RE = re.compile(r"</(p|div|li|h[1-6]|br)>|<br\s*/?>", re.IGNORECASE)


class GeoDirError(RuntimeError):
    """The directory API was unavailable or returned unusable data."""


class GeoDirHTTPError(GeoDirError):
    def __init__(self, status: int, url: str) -> None:
        super().__init__(f"HTTP {status} from directory API")
        self.status = status
        self.url = url


class TransportError(GeoDirError):
    """Network-level failure (timeout, DNS, connection reset)."""


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: dict[str, str]  # lower-case keys
    body: bytes


Transport = Callable[[str, float], HttpResponse]


def urllib_transport(url: str, timeout: float) -> HttpResponse:
    if not url.lower().startswith(("https://", "http://")):
        raise ValueError("Only http(s) URLs are allowed.")  # never file:/ or custom schemes
    req = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - scheme checked above
            body = r.read(MAX_RESPONSE_BYTES + 1)
            return HttpResponse(r.status, {k.lower(): v for k, v in r.headers.items()}, body)
    except urllib.error.HTTPError as e:
        return HttpResponse(e.code, {k.lower(): v for k, v in e.headers.items()},
                            e.read(MAX_RESPONSE_BYTES + 1))
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise TransportError(f"Network error: {type(e).__name__}") from e


def clean_text(value: str) -> str:
    """HTML -> plain text, with emails and phone numbers removed."""
    text = _BLOCK_RE.sub("\n", value)
    text = html.unescape(_TAG_RE.sub(" ", text))
    text = _EMAIL_RE.sub("", text)
    text = _PHONE_RE.sub("", text)
    return re.sub(r"[ \t\r\f\v]+", " ", re.sub(r"\n\s*\n+", "\n", text)).strip()


def _rendered(value: Any) -> str:
    if isinstance(value, dict):
        value = value.get("rendered") or value.get("raw") or ""
    return value if isinstance(value, str) else ""


def _plain(value: Any) -> str:
    v = clean_text(value if isinstance(value, str) else "")
    # GeoDirectory fills hidden addresses with this literal placeholder; treat it as empty.
    return "" if v.strip().lower() == "private address" else v


def category_info_key(category_name: str) -> str:
    """GeoDirectory stores per-category vendor text in ``category_info_<name>`` (max 50 chars)."""
    return ("category_info_" + re.sub(r"[^a-z0-9]+", "_", category_name.lower()).strip("_"))[:50]


def _num(value: Any, kind: type) -> Any:
    try:
        return kind(float(value))
    except (TypeError, ValueError):
        return kind(0)


def listing_from_api(raw: dict[str, Any],
                     detail_keys: dict[str, str] | None = None) -> Listing | None:
    """Whitelist-convert one API row. Returns None for unpublished/unusable rows."""
    try:
        lid = int(raw["id"])
    except (KeyError, TypeError, ValueError):
        return None
    if raw.get("status", "publish") != "publish":
        return None
    name = clean_text(_rendered(raw.get("title")))
    if not name:
        return None
    cats = []
    for c in raw.get("post_category") or []:
        n = c.get("name") if isinstance(c, dict) else None
        if isinstance(n, str) and n.strip():
            cats.append(html.unescape(n).strip())
    sa = raw.get("service_area")
    if isinstance(sa, list):
        sa = ", ".join(str(x) for x in sa)
    details = []
    for key, cat in (detail_keys or {}).items():
        v = raw.get(key)
        text = clean_text(v)[:MAX_DETAIL_CHARS] if isinstance(v, str) else ""
        if text and text.lower() != "none":
            details.append((cat, text))
    return Listing(
        id=lid, name=name, url=_plain(raw.get("link")),
        description=clean_text(_rendered(raw.get("content"))),
        categories=tuple(dict.fromkeys(cats)),
        city=_plain(raw.get("city")), region=_plain(raw.get("region")),
        country=_plain(raw.get("country")), service_area=_plain(sa),
        website=_plain(raw.get("website")), modified=_plain(raw.get("modified")),
        service_details=tuple(details),
        rating=_num(raw.get("rating"), float), rating_count=_num(raw.get("rating_count"), int),
    )


def category_from_api(raw: dict[str, Any]) -> Category | None:
    try:
        cid = int(raw["id"])
    except (KeyError, TypeError, ValueError):
        return None
    name = html.unescape(str(raw.get("name") or "")).strip()
    return Category(cid, name, str(raw.get("slug") or "")) if name else None


MAX_REVIEW_CHARS = 2000
# Reviews are requested with an explicit whitelist too: author name/email fields are never asked for.
REVIEW_FIELDS = ("id", "post", "post_id", "comment_post_ID", "rating", "comment_rating", "content",
                 "comment_content", "date", "date_gmt", "comment_date", "modified", "modified_gmt",
                 "status", "verified")
_APPROVED = {"approved", "approve", "publish", "published", "1", "true"}


def review_from_api(raw: dict[str, Any]) -> Review | None:
    """Whitelist-convert one review row; author names/emails are never read.

    ASSUMPTION (unverified; the live site has 0 reviews today): field names follow WordPress
    comment conventions. Verify against the first real review before relying on this parser.
    """
    try:
        rid = int(raw["id"])
        listing_id = int(raw.get("post") or raw.get("post_id") or raw.get("comment_post_ID"))
        rating = float(raw.get("rating") if raw.get("rating") is not None
                       else raw.get("comment_rating"))
    except (KeyError, TypeError, ValueError):
        return None
    status = str(raw.get("status", "approved")).strip().lower()
    if status not in _APPROVED or not 1 <= rating <= 5:
        return None  # unapproved/spam/trash reviews never influence recommendations
    text = clean_text(_rendered(raw.get("content") or raw.get("comment_content")))[:MAX_REVIEW_CHARS]
    created = _plain(raw.get("date_gmt") or raw.get("date") or raw.get("comment_date"))
    return Review(rid, listing_id, rating, text, created,
                  _plain(raw.get("modified_gmt") or raw.get("modified")) or created,
                  verified=raw.get("verified") is True)


@dataclass(frozen=True)
class ListingStub:
    id: int
    modified: str


class GeoDirClient:
    def __init__(
        self,
        settings: Settings,
        base_url: str | None = None,
        *,
        transport: Transport = urllib_transport,
        min_interval: float = 10.0,
        timeout: float = 15.0,
        max_retries: int = 2,
        per_page: int = 50,
        max_pages: int = 20,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        require_live(settings)
        self.base_url = (base_url or settings.wordpress_base_url or DEFAULT_BASE_URL).rstrip("/")
        if not self.base_url.startswith("https://"):
            raise ValueError("Directory base URL must use https")
        self._transport, self._timeout = transport, timeout
        self._min_interval, self._max_retries = min_interval, max_retries
        self._per_page, self._max_pages = per_page, max_pages
        self._clock, self._sleep = clock, sleep
        self._last_request: float | None = None
        self.request_count = 0

    # ---- low level -------------------------------------------------------------------
    def _throttle(self) -> None:
        if self._last_request is not None:
            wait = self._min_interval - (self._clock() - self._last_request)
            if wait > 0:
                self._sleep(wait)
        self._last_request = self._clock()

    def _get(self, path: str, params: dict[str, str | int]) -> tuple[Any, dict[str, str]]:
        url = f"{self.base_url}/wp-json/{path}?{urllib.parse.urlencode(params, safe=',')}"
        last: GeoDirError | None = None
        for attempt in range(self._max_retries + 1):
            self._throttle()
            self.request_count += 1
            try:
                resp = self._transport(url, self._timeout)
            except TransportError as e:
                last = e
            else:
                if len(resp.body) > MAX_RESPONSE_BYTES:
                    raise GeoDirError("Directory API response too large")
                if resp.status == 200:
                    try:
                        return json.loads(resp.body.decode("utf-8")), resp.headers
                    except (UnicodeDecodeError, ValueError) as e:
                        raise GeoDirError("Directory API returned invalid JSON") from e
                last = GeoDirHTTPError(resp.status, url)
                if resp.status != 429 and resp.status < 500:
                    raise last  # 4xx other than 429: retrying will not help
                retry_after = resp.headers.get("retry-after", "")
                if retry_after.isdigit() and attempt < self._max_retries:
                    self._sleep(min(int(retry_after), 60))
            if attempt < self._max_retries:
                self._sleep(2.0 * (2**attempt))
        assert last is not None
        raise last

    def _fetch_all(self, path: str, fields: tuple[str, ...], parse: Callable[[Any], Any],
                   extra: dict[str, str | int] | None = None) -> list[Any]:
        """Paginate, converting each row with ``parse`` and de-duplicating by ``.id``."""
        seen: set[int] = set()
        out: list[Any] = []
        for page in range(1, self._max_pages + 1):
            params = {"per_page": self._per_page, "page": page, **(extra or {})}
            if fields:
                params["_fields"] = ",".join(fields)
            try:
                rows, headers = self._get(path, params)
            except GeoDirHTTPError as e:
                if e.status == 400 and page > 1:  # WordPress: page number past the end
                    break
                raise
            if not isinstance(rows, list):
                raise GeoDirError("Unexpected directory API response shape")
            new = 0
            for row in rows:
                item = parse(row) if isinstance(row, dict) else None
                if item is not None and item.id not in seen:
                    seen.add(item.id)
                    out.append(item)
                    new += 1
            total_pages = headers.get("x-wp-totalpages", "")
            if (len(rows) < self._per_page or new == 0
                    or (total_pages.isdigit() and page >= int(total_pages))):
                break
        return out

    # ---- public API ------------------------------------------------------------------
    def fetch_listings(self, categories: list[Category] | None = None) -> list[Listing]:
        """``categories`` (if given) adds the vendor-written per-category specialty fields."""
        keys = {category_info_key(c.name): c.name for c in categories or []}
        return self._fetch_all("geodir/v2/listings", LISTING_FIELDS + tuple(keys),
                               lambda r: listing_from_api(r, keys))

    def fetch_categories(self) -> list[Category]:
        return self._fetch_all("geodir/v2/listings/categories", CATEGORY_FIELDS,
                               category_from_api)

    def fetch_listing_stubs(self) -> list[ListingStub]:
        """Cheap change detection: ids + modified stamps of every published listing."""
        def parse(r: dict[str, Any]) -> ListingStub | None:
            try:
                return ListingStub(int(r["id"]), _plain(r.get("modified")))
            except (KeyError, TypeError, ValueError):
                return None
        return self._fetch_all("geodir/v2/listings", ("id", "modified"), parse)

    def fetch_listing(self, listing_id: int, categories: list[Category]) -> Listing | None:
        """One listing by id (None if it is not published). Used for incremental updates."""
        keys = {category_info_key(c.name): c.name for c in categories}
        fields = ",".join(LISTING_FIELDS + tuple(keys))
        try:
            row, _ = self._get(f"geodir/v2/listings/{int(listing_id)}", {"_fields": fields})
        except GeoDirHTTPError as e:
            if e.status in {401, 403, 404}:
                return None
            raise
        return listing_from_api(row, keys) if isinstance(row, dict) else None

    def fetch_reviews(self) -> list[Review]:
        try:
            return self._fetch_all("geodir/v2/reviews", REVIEW_FIELDS, review_from_api)
        except GeoDirHTTPError as e:
            if e.status in {401, 403, 404}:
                return []  # reviews endpoint not public: treated as "no reviews", logged by caller
            raise

    def fetch_review(self, review_id: int) -> Review | None:
        try:
            row, _ = self._get(f"geodir/v2/reviews/{int(review_id)}",
                               {"_fields": ",".join(REVIEW_FIELDS)})
        except GeoDirHTTPError as e:
            if e.status in {401, 403, 404}:
                return None
            raise
        return review_from_api(row) if isinstance(row, dict) else None

    def fetch_snapshot(self) -> Snapshot:
        categories = self.fetch_categories()
        listings = self.fetch_listings(categories)
        reviews = self.fetch_reviews()
        if reviews:  # the review set is authoritative for the rating aggregate
            by: dict[int, list[float]] = {}
            for r in reviews:
                by.setdefault(r.listing_id, []).append(r.rating)
            from dataclasses import replace
            listings = [replace(x, rating=round(sum(by[x.id]) / len(by[x.id]), 2),
                                rating_count=len(by[x.id])) if x.id in by else x
                        for x in listings]
        return Snapshot(tuple(listings), tuple(categories), time.time(), source=self.base_url,
                        reviews=tuple(sorted(reviews, key=lambda r: r.id)))
