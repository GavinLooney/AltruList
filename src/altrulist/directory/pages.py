"""Public-page watcher: detects changes to the website pages Truly's site facts rely on.

Only an allow-list of public pages (the source pages of ``site_facts``) is ever fetched, using
conditional requests (ETag / Last-Modified) so unchanged pages cost a tiny 304. Only a content
hash and a few extracted figures are stored, never page text. A change never edits a fact:
it raises an alert for a human to review (pricing and registration answers are sensitive).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from altrulist.truly.site_facts import FACTS, SiteFact

DEFAULT_PAGE_STATE = Path("data/local/page_state.json")  # git-ignored
MAX_PAGE_BYTES = 1_500_000
PRIVATE_PATH = re.compile(r"/(wp-admin|wp-login|my-account|account|cart|checkout|dashboard|"
                          r"members?|orders?|billing|invoices?|login|register)(/|$)", re.IGNORECASE)
_PRICE = re.compile(r"\$\s?(\d+(?:\.\d{2})?)\s*(?:/|per|a)\s*(year|yr|month|mo|annum)", re.IGNORECASE)
_SCRIPT = re.compile(r"<(script|style)\b.*?</\1>", re.IGNORECASE | re.DOTALL)
_TAG = re.compile(r"<[^>]+>")


@dataclass(frozen=True)
class PageResult:
    status: int
    body: bytes = b""
    etag: str = ""
    last_modified: str = ""


@dataclass(frozen=True)
class FactAlert:
    fact_id: str
    url: str
    problem: str  # price_changed | quote_missing
    detail: str


@dataclass
class PageReport:
    checked: int = 0
    not_modified: int = 0
    changed: list[str] = field(default_factory=list)
    alerts: list[FactAlert] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    skipped_private: list[str] = field(default_factory=list)


def allowed_pages(facts: tuple[SiteFact, ...] = FACTS) -> list[str]:
    return sorted({f.source_url for f in facts
                   if urlsplit(f.source_url).scheme == "https"
                   and not PRIVATE_PATH.search(urlsplit(f.source_url).path)})


def page_text(body: bytes) -> str:
    html = body[:MAX_PAGE_BYTES].decode("utf-8", errors="replace")
    return re.sub(r"\s+", " ", _TAG.sub(" ", _SCRIPT.sub(" ", html))).strip()


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9$ ]+", "", re.sub(r"\s+", " ", s.lower())).strip()


def urllib_page_fetch(url: str, headers: dict[str, str]) -> PageResult:  # pragma: no cover - network
    if not url.lower().startswith(("https://", "http://")):
        raise ValueError("Only http(s) URLs are allowed.")  # never file:/ or custom schemes
    req = urllib.request.Request(url, headers={"User-Agent": "AltruListTruly/0.1 (page change check)",
                                               **headers})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:  # nosec B310 - http(s) only (checked above)
            return PageResult(r.status, r.read(MAX_PAGE_BYTES + 1), r.headers.get("ETag", ""),
                              r.headers.get("Last-Modified", ""))
    except urllib.error.HTTPError as e:
        return PageResult(e.code, b"", e.headers.get("ETag", "") if e.headers else "")


class PageWatcher:
    def __init__(self, state_path: str | os.PathLike[str] | None = DEFAULT_PAGE_STATE,
                 facts: tuple[SiteFact, ...] = FACTS, *, min_interval_s: float = 10.0,
                 clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.path = Path(state_path) if state_path else None
        self.facts, self.min_interval = facts, min_interval_s
        self._clock, self._sleep = clock, sleep
        self.state: dict[str, dict[str, object]] = {}
        if self.path and self.path.exists():
            try:
                self.state = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self.state = {}

    def _save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(self.state, fh)
        os.replace(tmp, self.path)

    def check(self, fetch: Callable[[str, dict[str, str]], PageResult],
              urls: list[str] | None = None) -> PageReport:
        rep = PageReport()
        allowed = set(allowed_pages(self.facts))
        for i, url in enumerate(urls if urls is not None else sorted(allowed)):
            if url not in allowed:
                rep.skipped_private.append(url)  # never fetch anything outside the allow-list
                continue
            if i:
                self._sleep(self.min_interval)  # honour the site's crawl-delay
            prev = self.state.get(url, {})
            cond: dict[str, str] = {}
            if prev.get("etag"):
                cond["If-None-Match"] = str(prev["etag"])
            if prev.get("last_modified"):
                cond["If-Modified-Since"] = str(prev["last_modified"])
            try:
                res = fetch(url, cond)
            except Exception as e:  # noqa: BLE001
                rep.errors.append(f"{url}: {type(e).__name__}")
                continue
            rep.checked += 1
            if res.status == 304:
                rep.not_modified += 1
                continue
            if res.status != 200 or len(res.body) > MAX_PAGE_BYTES:
                rep.errors.append(f"{url}: HTTP {res.status}")
                continue
            text = page_text(res.body)
            digest = hashlib.sha256(text.encode()).hexdigest()[:20]
            prices = sorted({f"{m.group(1)}/{m.group(2).lower()[:2]}" for m in _PRICE.finditer(text)})
            if prev and prev.get("hash") != digest:
                rep.changed.append(url)
            self.state[url] = {"etag": res.etag, "last_modified": res.last_modified, "hash": digest,
                               "checked_at": self._clock(), "prices": prices}
            rep.alerts.extend(self._verify_facts(url, text, prices))
        self._save()
        return rep

    def _verify_facts(self, url: str, text: str, prices: list[str]) -> list[FactAlert]:
        out: list[FactAlert] = []
        norm = _norm(text)
        for f in self.facts:
            if f.source_url != url:
                continue
            quotes = [q for q in f.source_quote.split(" / ") if q.strip()]
            missing = [q for q in quotes if _norm(q)[:60] not in norm]
            if missing:
                out.append(FactAlert(f.id, url, "quote_missing",
                                     "the public wording this answer relies on was not found"))
            if f.needs_owner_confirmation and "$" in f.answer:
                expected = {f"{m.group(1)}/{m.group(2).lower()[:2]}" for m in _PRICE.finditer(f.answer)}
                if expected and prices and not expected & set(prices):
                    out.append(FactAlert(f.id, url, "price_changed",
                                         f"page now shows {', '.join(prices)}; fact says "
                                         f"{', '.join(sorted(expected))}"))
        return out
