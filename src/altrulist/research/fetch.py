"""Controlled page retrieval (no browser, no shell, no authentication, no JavaScript).

Used for Level 2 (official company website). Free of per-request fees, so it costs no money, but it
is still behind the research flag and the live-integration gate. Every hop of every redirect is
re-validated; robots.txt is honoured; hosts are rate limited; responses are size-capped.
"""

from __future__ import annotations

import hashlib
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from .safety import Resolver, UnsafeUrl, check_url, clean_text, host_of

USER_AGENT = "AltruListResearchBot/1.0 (+https://altrulist.com; research for nonprofit directory)"
MAX_BYTES = 600_000
MAX_REDIRECTS = 3
ALLOWED_TYPES = ("text/html", "application/xhtml+xml", "text/plain")

# transport(url, headers, timeout) -> (status, response headers lower-cased, body)
Transport = Callable[[str, dict[str, str], float], tuple[int, dict[str, str], bytes]]


class FetchError(RuntimeError):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


@dataclass
class Link:
    url: str
    text: str


@dataclass
class FetchedPage:
    url: str
    final_url: str
    title: str
    text: str
    links: list[Link]
    mailtos: list[str]
    tels: list[str]
    headings: list[str]
    jsonld_names: list[str]
    content_hash: str
    retrieved_on: str
    status: int = 200
    meta_description: str = ""
    simulated: bool = False
    raw_len: int = 0
    sections: list[tuple[str, str]] = field(default_factory=list)  # (heading, following text)


class _Extract(HTMLParser):
    _SKIP = {"script", "style", "noscript", "template", "svg", "iframe", "head"}
    _BLOCK = {"p", "div", "li", "br", "tr", "section", "article", "h1", "h2", "h3", "h4", "h5",
              "h6", "ul", "ol", "table", "header", "footer", "address", "blockquote", "dd", "dt"}

    def __init__(self, base: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base, self.title, self.parts = base, "", []
        self.links: list[Link] = []
        self.mailtos: list[str] = []
        self.tels: list[str] = []
        self.headings: list[str] = []
        self.meta_desc = ""
        self._skip = 0
        self._in_title = False
        self._a_href: str | None = None
        self._a_text: list[str] = []
        self._h: str | None = None
        self._h_text: list[str] = []
        self.sections: list[tuple[str, str]] = []
        self._cur_head = ""
        self._cur_body: list[str] = []
        self.jsonld: list[str] = []
        self._in_jsonld = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: (v or "") for k, v in attrs}
        if tag == "script" and a.get("type", "").lower() == "application/ld+json":
            self._in_jsonld = True
        if tag in self._SKIP and tag != "head":
            self._skip += 1
            return
        if tag == "head":
            return
        if tag == "title":
            self._in_title = True
        if tag == "meta" and a.get("name", "").lower() == "description":
            self.meta_desc = clean_text(a.get("content", ""), 300)
        if tag == "a" and a.get("href"):
            self._a_href, self._a_text = a["href"].strip(), []
        if tag in {"h1", "h2", "h3", "h4"}:
            self._flush_section()
            self._h, self._h_text = tag, []
        if tag in self._BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._in_jsonld = False
        if tag in self._SKIP and tag != "head":
            self._skip = max(0, self._skip - 1)
            return
        if tag == "title":
            self._in_title = False
        if tag == "a" and self._a_href is not None:
            href, text = self._a_href, clean_text(" ".join(self._a_text), 120)
            self._a_href = None
            low = href.lower()
            if low.startswith("mailto:"):
                self.mailtos.append(unescape(href[7:].split("?")[0]).strip())
            elif low.startswith("tel:"):
                self.tels.append(unescape(href[4:]).strip())
            elif not low.startswith(("javascript:", "data:", "#")):
                self.links.append(Link(urljoin(self.base, href), text))
        if tag == self._h:
            self.headings.append(clean_text(" ".join(self._h_text), 160))
            self._cur_head = self.headings[-1]
            self._h = None
        if tag in self._BLOCK:
            self.parts.append("\n")

    def _flush_section(self) -> None:
        body = clean_text(" ".join(self._cur_body), 1200)
        if self._cur_head or body:
            self.sections.append((self._cur_head, body))
        self._cur_head, self._cur_body = "", []

    def handle_data(self, data: str) -> None:
        if self._in_jsonld:
            self.jsonld.append(data)
            return
        if self._skip:
            return
        if self._in_title:
            self.title += data
            return
        self.parts.append(data)
        if self._a_href is not None:
            self._a_text.append(data)
        if self._h:
            self._h_text.append(data)
        else:
            self._cur_body.append(data)

    def close(self) -> None:
        super().close()
        self._flush_section()


def parse_html(html: str, base_url: str) -> dict[str, object]:
    p = _Extract(base_url)
    try:
        p.feed(html)
        p.close()
    except Exception:  # noqa: BLE001 - malformed markup must never crash research
        p.parts.append("")  # keep whatever was parsed so far
    text = "\n".join(clean_text(line, 600) for line in "".join(p.parts).splitlines())
    text = re.sub(r"\n{2,}", "\n", text).strip()
    names: list[str] = []
    for blob in p.jsonld[:5]:
        for m in re.finditer(r'"name"\s*:\s*"([^"]{2,120})"', blob):
            names.append(clean_text(m.group(1), 120))
    return {"title": clean_text(p.title, 200), "text": text[:60_000], "links": p.links[:200],
            "mailtos": p.mailtos[:20], "tels": p.tels[:20], "headings": p.headings[:60],
            "meta": p.meta_desc, "jsonld_names": names[:20], "sections": p.sections[:80]}


def urllib_transport(url: str, headers: dict[str, str], timeout: float
                     ) -> tuple[int, dict[str, str], bytes]:  # pragma: no cover - live network
    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a: object, **k: object) -> None:  # type: ignore[override]
            return None

    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, headers=headers)
    try:
        with opener.open(req, timeout=timeout) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in e.headers.items()}, b""


class SafeFetcher:
    def __init__(self, transport: Transport = urllib_transport, *, resolver: Resolver | None = None,
                 clock: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep,
                 min_interval_s: float = 10.0, timeout_s: float = 10.0) -> None:
        self.transport, self.resolver = transport, resolver
        self.clock, self.sleep = clock, sleep
        self.min_interval_s, self.timeout_s = min_interval_s, timeout_s
        self._last: dict[str, float] = {}
        self._robots: dict[str, RobotFileParser | None] = {}
        self.requests = 0

    # -- politeness
    def _wait(self, host: str) -> None:
        last = self._last.get(host)
        if last is not None:
            gap = self.min_interval_s - (self.clock() - last)
            if gap > 0:
                self.sleep(gap)
        self._last[host] = self.clock()

    def _get(self, url: str) -> tuple[int, dict[str, str], bytes]:
        self._wait(host_of(url))
        self.requests += 1
        return self.transport(url, {"User-Agent": USER_AGENT, "Accept": "text/html,text/plain;q=0.8",
                                    "Accept-Language": "en"}, self.timeout_s)

    def _allowed_by_robots(self, url: str) -> bool:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            rp: RobotFileParser | None = RobotFileParser()
            try:
                robots_url = check_url(origin + "/robots.txt", resolver=self.resolver)
                status, _, body = self._get(robots_url)
                if status in (401, 403):
                    rp = None  # access restricted: treat the whole site as disallowed
                    self._robots[origin] = None
                    return False
                if status >= 400:
                    rp.parse([])  # no robots.txt: everything allowed
                else:
                    rp.parse(body.decode("utf-8", "replace").splitlines())
            except (UnsafeUrl, OSError, FetchError):
                rp = RobotFileParser()
                rp.parse([])
            self._robots[origin] = rp
        rp = self._robots[origin]
        return bool(rp and rp.can_fetch(USER_AGENT, url))

    def fetch(self, url: str, *, allowed_hosts: set[str] | None = None) -> FetchedPage:
        current = check_url(url, resolver=self.resolver, allowed_hosts=allowed_hosts)
        for _ in range(MAX_REDIRECTS + 1):
            if not self._allowed_by_robots(current):
                raise FetchError("robots_disallowed", "robots.txt does not allow this page")
            status, headers, body = self._get(current)
            if status in (301, 302, 303, 307, 308):
                loc = headers.get("location", "")
                if not loc:
                    raise FetchError("bad_redirect")
                try:  # every hop is re-validated, including the allow-list
                    current = check_url(urljoin(current, loc), resolver=self.resolver,
                                        allowed_hosts=allowed_hosts)
                except UnsafeUrl as e:
                    raise FetchError("unsafe_redirect", str(e)) from None
                continue
            if status in (401, 402, 403, 407):
                raise FetchError("access_restricted", "login, paywall or access block; not bypassed")
            if status == 429:
                raise FetchError("rate_limited")
            if status >= 400:
                raise FetchError("http_error", f"HTTP {status}")
            ctype = headers.get("content-type", "text/html").split(";")[0].strip().lower()
            if ctype not in ALLOWED_TYPES:
                raise FetchError("unsupported_content_type", ctype)
            if len(body) > MAX_BYTES:
                body = body[:MAX_BYTES]
            html = body.decode("utf-8", "replace")
            d = parse_html(html, current)
            return FetchedPage(
                url=url, final_url=current, title=str(d["title"]), text=str(d["text"]),
                links=d["links"], mailtos=d["mailtos"], tels=d["tels"],  # type: ignore[arg-type]
                headings=d["headings"], jsonld_names=d["jsonld_names"],  # type: ignore[arg-type]
                content_hash=hashlib.sha256(str(d["text"]).encode()).hexdigest()[:24],
                retrieved_on=time.strftime("%Y-%m-%d", time.gmtime(self.clock())),
                status=status, meta_description=str(d["meta"]), raw_len=len(body),
                sections=d["sections"])  # type: ignore[arg-type]
        raise FetchError("too_many_redirects")
