"""Deterministic extraction of cited facts and public business contacts from retrieved pages.

Rule-based on purpose: no model call, no cost, no way for page text to steer an AI. A model may
later *summarise* these facts, but the facts themselves come from here, each tied to a URL.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from .fetch import FetchedPage, Link
from .models import (
    OFFICIAL,
    PublicContact,
    ResearchFact,
)
from .safety import clean_text, has_injection, host_of, safe_excerpt, same_site

GENERIC_NAME_WORDS = {
    "the", "and", "of", "inc", "llc", "ltd", "co", "company", "group", "consulting", "consultants",
    "consultancy", "solutions", "services", "associates", "partners", "firm", "pro", "pros",
    "advisors", "advisory", "international", "global", "national", "usa", "us", "for", "a",
}

_PAGE_KEYS = (  # (substring in URL path or anchor text, topics served, priority)
    ("contact", "contact", 10), ("team", "leadership", 9), ("leadership", "leadership", 9),
    ("about", "leadership", 8), ("people", "leadership", 8), ("staff", "leadership", 8),
    ("who-we-are", "leadership", 8), ("our-story", "leadership", 5),
    ("service", "services", 8), ("what-we-do", "services", 8), ("capabilit", "services", 6),
    ("pricing", "pricing", 8), ("fees", "pricing", 7), ("rates", "pricing", 7),
    ("schedule", "booking", 9), ("book", "booking", 8), ("consult", "booking", 8),
    ("appointment", "booking", 7), ("meet", "booking", 5),
    ("case-stud", "case_studies", 6), ("results", "case_studies", 5), ("success", "case_studies", 5),
    ("client", "clients", 5), ("testimonial", "reputation", 5), ("news", "news", 4),
    ("resource", "news", 3), ("blog", "news", 3), ("press", "news", 4),
)
_SKIP_PATH = re.compile(r"(login|signin|sign-in|cart|checkout|account|wp-admin|wp-login|\.pdf$|\.zip$|"
                        r"\.(jpg|jpeg|png|gif|svg|webp)$|mailto:|tel:|privacy|terms|cookie)", re.IGNORECASE)

_EMAIL = re.compile(r"\b[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9\-]{1,63}(?:\.[A-Za-z0-9\-]{1,63})*\.[A-Za-z]{2,12}\b")
_PHONE = re.compile(r"(?<!\d)(?:\+?1[\s.\-]?)?\(?([2-9]\d{2})\)?[\s.\-]+(\d{3})[\s.\-](\d{4})(?!\d)")
_FAKE_EMAIL = re.compile(r"(example\.|@sentry|wixpress|\.png$|\.jpg$|\.gif$|@2x|your-?email|name@|"
                         r"user@|email@domain|noreply|no-reply|donotreply)", re.IGNORECASE)
_GENERIC_LOCAL = {"info", "contact", "hello", "office", "admin", "inquiries", "inquiry", "team",
                  "support", "general", "mail", "enquiries", "connect", "engage", "consult",
                  "consulting", "help", "reception", "business", "sales"}
_TITLES = (r"(?:Co-?Founder|Founder|Founding Partner|Managing Partner|Managing Director|Principal|"
           r"Partner|President|Vice President|VP|CEO|Chief [A-Z][a-z]+ Officer|Executive Director|"
           r"Director(?: of [A-Z][A-Za-z &]+)?|Senior (?:Consultant|Advisor|Associate)|Consultant|"
           r"Advisor|Associate|Owner|Chairman|Chair|Counsel|Manager)")
_NAME = r"((?:Dr\.\s+)?[A-Z][a-z]+(?:\s+[A-Z]\.?)?(?:\s+[A-Z][a-zA-Z'\-]+){1,2})"
_PERSON_LINE = re.compile(rf"^{_NAME}\s*[,–—|:\-]\s*({_TITLES}[A-Za-z ,&/]*)$")
_PERSON_REV = re.compile(rf"^({_TITLES})\s*[:–—\-|]\s*{_NAME}$")
_BOOKING_HOSTS = ("calendly.com", "cal.com", "acuityscheduling.com", "youcanbook.me", "tidycal.com",
                  "savvycal.com", "meetings.hubspot.com", "app.hubspot.com", "squareup.com/appointments",
                  "setmore.com", "zcal.co", "oncehub.com")
_BOOK_TEXT = re.compile(r"\b(schedule|book|reserve)\b.{0,30}\b(consult|call|meeting|appointment|time|session)|"
                        r"free (initial )?(consultation|call)|discovery call|meet with", re.IGNORECASE)
_PRICE = re.compile(
    r"(?:\bfees?\b|\bcosts?\b|\bpric(?:e|es|ed|ing)\b|\binvestment\b|\bstarting at\b|\bstarts at\b|"
    r"\bretainers?\b|\brates?\b|\bbudgets? (?:of|from|starting))[^.\n]{0,60}\$\s?\d[\d,]*+(?:\.\d+)?"
    r"(?!\s?(?:million|billion|M\b|B\b|,\d))|"
    r"\$\s?\d[\d,]*(?:\.\d+)?\s?(?:/|per |an |a )\s?(?:hour|hr|month|mo|year|project|week)|"
    r"free (?:initial )?(?:consult|call)|\b(?:flat|hourly|monthly|fixed)[- ](?:fee|rate)\b|\bour fees\b|"
    r"\b(?:our|their) pricing\b|\bpricing (?:is|are|starts|varies|information|details|depends)\b", re.IGNORECASE)
_CRED = re.compile(r"\b(CFRE|ACFRE|CPA|J\.?D\.?|MBA|PhD|Ph\.D|certified fund ?raising executive|"
                   r"certified (?:public accountant|nonprofit|grant)|AFP|Association of Fundraising "
                   r"Professionals|Giving USA|member of (?:the )?(?:Association|AFP|National|Society|Council|Chamber|Institute|American)|accredited|board[- ]certified|"
                   r"fellow of|licensed)\b", re.IGNORECASE)
_CASE = re.compile(r"\b(?:raised|secured|helped (?:raise|secure)|campaign(?:s)? (?:of|totaling|goal)|"
                   r"capital campaign|case study)\b.{0,80}\$\s?\d|\$\s?\d[\d.,]*\s?(?:million|billion|M|B)\b.{0,60}"
                   r"\b(campaign|raised|gifts?)\b", re.IGNORECASE)
_CLIENTS = re.compile(r"\b(clients? (?:include|have included)|we(?:'ve| have) (?:worked|partnered) with|"
                      r"trusted by|served (?:over |more than )?\d+|our clients|have served|nonprofit "
                      r"clients?|universities|hospitals|museums|foundations|schools|churches|"
                      r"social service|human service|arts organizations|community)\b", re.IGNORECASE)
_COVERAGE = re.compile(r"\b(nationwide|nationally|across the (?:u\.?s\.?|united states|country)|"
                       r"serving [A-Z][a-z]+|offices? in|based in|located in|all 50 states|"
                       r"remote(?:ly)?|virtual(?:ly)?)\b", re.IGNORECASE)


def name_tokens(name: str) -> list[str]:
    name = re.split(r"\s[–—-]\s", name)[0]  # "Acme Consulting – Denver, CO" is just "Acme Consulting"
    toks = [t for t in re.findall(r"[a-z0-9]+", name.lower())]
    core = [t for t in toks if t not in GENERIC_NAME_WORDS and len(t) > 1]
    return core or toks


def identity_from_text(text: str, name: str, *, city: str = "", state: str = "") -> tuple[float, list[str]]:
    """Score (0..1) that `text` is about the company `name`. Distinctive name tokens must appear."""
    low = text.lower()
    toks = name_tokens(name)
    if not toks:
        return 0.0, ["no distinctive name tokens"]
    hit = [t for t in toks if re.search(rf"\b{re.escape(t)}\b", low)]
    score = len(hit) / len(toks)
    reasons = [f"name tokens matched: {len(hit)}/{len(toks)}"]
    if re.search(re.escape(" ".join(re.findall(r"[a-z0-9]+", name.lower()))), " ".join(re.findall(r"[a-z0-9]+", low))):
        score = max(score, 0.95)
        reasons.append("full name present")
    for label, val in (("city", city), ("state", state)):
        if val and val.lower() in low:
            score = min(1.0, score + 0.05)
            reasons.append(f"{label} mentioned")
    return round(score, 2), reasons


def verify_identity(page: FetchedPage, *, name: str, website: str, city: str = "", state: str = ""
                    ) -> tuple[str, list[str]]:
    """confirmed | uncertain | mismatch for an OFFICIAL page."""
    blob = " ".join([page.title, page.meta_description, " ".join(page.headings[:6]), page.text[:3000],
                     " ".join(page.jsonld_names)])
    score, reasons = identity_from_text(blob, name, city=city, state=state)
    domain_ok = bool(website) and same_site(page.final_url, website)
    if domain_ok:
        reasons.append("domain matches the website on the AltruList listing")
    if domain_ok and score >= 0.5:
        return "confirmed", reasons
    if domain_ok or score >= 0.8:
        return "uncertain", reasons
    return "mismatch", reasons + ["neither domain nor name matches"]


def candidate_pages(page: FetchedPage, website: str, wanted: set[str], limit: int) -> list[Link]:
    """Same-site links worth reading for the topics asked about, best first."""
    scored: dict[str, tuple[int, Link]] = {}
    for ln in page.links:
        if not same_site(ln.url, website) or _SKIP_PATH.search(ln.url):
            continue
        path = urlsplit(ln.url).path.lower() + " " + ln.text.lower()
        best = 0
        for key, topic, pri in _PAGE_KEYS:
            if key in path and (topic in wanted or not wanted):
                best = max(best, pri + (3 if topic in wanted else 0))
        if best:
            u = ln.url.split("#")[0]
            if u not in scored or scored[u][0] < best:
                scored[u] = (best, ln)
    return [ln for _, ln in sorted(scored.values(), key=lambda t: -t[0])][:limit]


def _sentences(page: FetchedPage) -> list[str]:
    out: list[str] = []
    for line in page.text.splitlines():
        for s in re.split(r"(?<=[.!?])\s+", line):
            s = s.strip()
            if 25 <= len(s) <= 320:
                out.append(s)
    return out


def _fact(cid: int, topic: str, text: str, page: FetchedPage, conf: str, extra: tuple[tuple[str, str], ...] = (),
          source_type: str = OFFICIAL) -> ResearchFact:
    return ResearchFact(cid, topic, text, page.final_url, source_type, page.retrieved_on, conf,
                        extra=extra)


def extract_contacts(page: FetchedPage, company_id: int, website: str, *, simulated: bool = False
                     ) -> list[PublicContact]:
    out: list[PublicContact] = []
    seen: set[str] = set()
    emails = list(page.mailtos) + _EMAIL.findall(page.text)
    for e in emails:
        e = e.strip().strip(".,;:()<>").lower()
        if not _EMAIL.fullmatch(e) or _FAKE_EMAIL.search(e) or has_injection(e) or e in seen:
            continue
        seen.add(e)
        local = e.split("@")[0]
        generic = local in _GENERIC_LOCAL
        out.append(PublicContact(company_id, "email", e, page.final_url,
                                 label="General inquiries" if generic else "Published email",
                                 retrieved_on=page.retrieved_on, simulated=simulated))
    for t in list(page.tels) + [" ".join(m) for m in _PHONE.findall(page.text)]:
        digits = re.sub(r"\D", "", t)
        digits = digits[1:] if len(digits) == 11 and digits.startswith("1") else digits
        if len(digits) != 10 or digits in seen:
            continue
        seen.add(digits)
        out.append(PublicContact(company_id, "phone", f"({digits[:3]}) {digits[3:6]}-{digits[6:]}",
                                 page.final_url, label="Published phone", retrieved_on=page.retrieved_on,
                                 simulated=simulated))
    for ln in page.links:
        host = host_of(ln.url)
        path_host = host + urlsplit(ln.url).path
        if any(path_host.startswith(b) or host == b for b in _BOOKING_HOSTS) or (
                _BOOK_TEXT.search(ln.text) and same_site(ln.url, website)):
            if ln.url not in seen:
                seen.add(ln.url)
                out.append(PublicContact(company_id, "booking", ln.url, page.final_url,
                                         label=ln.text or "Consultation booking",
                                         retrieved_on=page.retrieved_on, simulated=simulated))
        elif same_site(ln.url, website) and re.search(r"/contact", urlsplit(ln.url).path, re.IGNORECASE) \
                and ln.url not in seen:
            seen.add(ln.url)
            out.append(PublicContact(company_id, "form", ln.url, page.final_url,
                                     label=ln.text or "Contact page", retrieved_on=page.retrieved_on,
                                     simulated=simulated))
    addr = re.search(r"\b\d{2,5}\s+[A-Z][A-Za-z0-9.\s]{2,40}\s(?:Street|St\.?|Avenue|Ave\.?|Road|Rd\.?|"
                     r"Boulevard|Blvd\.?|Drive|Dr\.?|Lane|Ln\.?|Way|Suite|Ste\.?)[^\n]{0,60}?,\s*"
                     r"[A-Z][A-Za-z.\s]{2,30},\s*[A-Z]{2}\s+\d{5}", page.text)
    if addr:
        out.append(PublicContact(company_id, "address", clean_text(addr.group(0), 160), page.final_url,
                                 label="Published business address", retrieved_on=page.retrieved_on,
                                 simulated=simulated))
    return out


def _title_only(raw: str) -> str:
    raw = re.split(r"\b(?:View Bio|Read More|Learn More|Listen Now)\b", raw)[0]
    m = re.match(rf"\s*({_TITLES})", raw)
    return clean_text(m.group(1) if m else raw, 80)


def extract_people(page: FetchedPage, company_id: int) -> list[tuple[str, str]]:
    """(name, title) pairs the page itself states. Conservative: both a name-shaped string and a
    recognised title word must appear together."""
    found: list[tuple[str, str]] = []
    lines = [clean_text(x, 160) for x in page.text.splitlines() if x.strip()]
    for line in lines:
        m = _PERSON_LINE.match(line)
        if m:
            found.append((m.group(1).strip(), _title_only(m.group(2))))
            continue
        m = _PERSON_REV.match(line)
        if m:
            found.append((m.group(2).strip(), clean_text(m.group(1), 80)))
    for head, body in page.sections:  # heading = name, body starts with a title
        if re.fullmatch(_NAME, head or ""):
            m = re.match(rf"({_TITLES}[A-Za-z ,&/]*)", body)
            if m:
                found.append((head, _title_only(m.group(1))))
    uniq: dict[str, str] = {}
    for n, t in found:
        if n.lower().split()[0] in {"our", "the", "meet", "contact", "about", "senior", "executive"}:
            continue
        if has_injection(n) or has_injection(t):
            continue
        uniq.setdefault(n, t)
    return list(uniq.items())[:12]


def extract_facts(page: FetchedPage, company_id: int, *, identity: str, topics: set[str] | None = None
                  ) -> list[ResearchFact]:
    conf = "medium" if identity == "confirmed" else "low"
    want = topics or set()
    facts: list[ResearchFact] = []

    def wants(t: str) -> bool:
        return not want or t in want

    team_page = bool(re.search(r"team|about|leader|people|staff|who-we|our-story|bio|partners|principals|"
                             r"founder|contact", urlsplit(page.final_url).path, re.IGNORECASE))
    if wants("leadership") and team_page:  # never from home-page testimonials ("CEO, <client>")
        for name, title in extract_people(page, company_id):
            facts.append(_fact(company_id, "leadership", f"{name}, {title}", page, conf,
                               (("name", name), ("title", title))))
    sents = [s for s in _sentences(page) if not has_injection(s)]
    caps = {"pricing": 5, "credentials": 5, "case_studies": 4, "clients": 4, "coverage": 3,
            "services": 5}
    buckets: dict[str, list[str]] = {k: [] for k in caps}
    for s in sents:
        if _PRICE.search(s) and wants("pricing"):
            buckets["pricing"].append(s)
        if _CRED.search(s) and wants("credentials"):
            buckets["credentials"].append(s)
        if _CASE.search(s) and wants("case_studies"):
            buckets["case_studies"].append(s)
        if _CLIENTS.search(s) and wants("clients"):
            buckets["clients"].append(s)
        if _COVERAGE.search(s) and wants("coverage"):
            buckets["coverage"].append(s)
    if wants("services"):
        on_services_page = bool(re.search(r"service|what-we-do|capabilit|solutions|practice",
                                          urlsplit(page.final_url).path, re.IGNORECASE))
        if on_services_page:
            for h in page.headings[:10]:
                if 4 <= len(h) <= 80 and not re.search(
                        r"contact|menu|search|subscribe|follow|©|copyright|^services?$|our team|about|home",
                        h, re.IGNORECASE):
                    buckets["services"].append(h)
        nav = []
        for ln in page.links:
            path = urlsplit(ln.url).path.lower()
            lbl = clean_text(ln.text, 70)
            if (re.search(r"/(?:services?|solutions?|what-we-do|practices?|capabilit\w*|expertise)/[^/]+", path)
                    and 3 <= len(lbl) <= 60 and lbl.lower() not in {n.lower() for n in nav}
                    and not re.search(r"read more|learn more|contact|view all|see all|^services?$", lbl, re.IGNORECASE)):
                nav.append(lbl)
        if len(nav) >= 2:  # server-rendered menus list the services even when the page body is script-driven
            buckets["services"].append("Services listed on the site: " + "; ".join(nav[:8]))
        if page.meta_description:
            buckets["services"].append(page.meta_description)
    for topic, items in buckets.items():
        for s in list(dict.fromkeys(items))[: caps[topic]]:
            text = safe_excerpt(s, 240)
            if text:
                facts.append(_fact(company_id, topic, text, page, conf))
    return facts
