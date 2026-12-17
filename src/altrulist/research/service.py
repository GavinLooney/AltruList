"""ResearchService: cache-first, level-driven, budgeted, evidence-recording research per listing."""

from __future__ import annotations

import re
from datetime import date

from ..directory.models import Listing
from .budget import ResearchBlocked, ResearchBudget
from .cache import ResearchCache
from .extract import (
    candidate_pages,
    extract_contacts,
    extract_facts,
    identity_from_text,
    verify_identity,
)
from .fetch import FetchedPage, FetchError, SafeFetcher
from .models import (
    CUSTOMER_OPINION,
    INDEPENDENT,
    OFFICIAL,
    V_CORROBORATED,
    Conflict,
    Evidence,
    PublicContact,
    ResearchFact,
    ResearchResult,
)
from .planner import L2_OFFICIAL, L3_INDEPENDENT, Plan
from .providers import DisabledProvider, SearchProvider, build_query
from .safety import UnsafeUrl, host_of, registrable, safe_excerpt, same_site

_REVIEW_SITES = ("yelp.com", "trustpilot.com", "glassdoor.com", "google.com", "facebook.com",
                 "bbb.org", "indeed.com", "g2.com", "clutch.co", "mapquest.com")
_SOCIAL = ("linkedin.com", "twitter.com", "x.com", "instagram.com")
_STATE_RE = re.compile(r"\b(Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|"
                       r"Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|"
                       r"Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|"
                       r"New Mexico|New York|North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|"
                       r"Rhode Island|South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|"
                       r"West Virginia|Wisconsin|Wyoming)\b")


class ResearchService:
    def __init__(self, cache: ResearchCache, budget: ResearchBudget, fetcher: SafeFetcher | None = None,
                 search: SearchProvider | None = None, *, simulated: bool = False) -> None:
        self.cache, self.budget = cache, budget
        self.fetcher = fetcher
        self.search_provider: SearchProvider = search or DisabledProvider()
        self.simulated = simulated or bool(getattr(search, "simulated", False))
        self.failures: list[str] = []
        self.proposals: object | None = None  # ProposalQueue; research never edits listings itself

    # ------------------------------------------------------------------------------------
    def researched(self, listing: Listing, plan: Plan, conv: str, today: date) -> ResearchResult:
        res = ResearchResult(listing.id, plan.wanted_level, 1, simulated=self.simulated)
        res.limitations.extend(plan.limitations)
        topics = set(plan.topics)
        stale = [t for t in plan.stale if t in topics]
        self.budget.record("request", conv, 0.0, company=listing.id, level=plan.level)
        if plan.use_network and stale:
            self.cache.note_lookup(False)
            try:
                self.budget.check_active()
                with self.budget.slot():
                    self._run(listing, plan, set(stale), conv, today, res)
            except ResearchBlocked as e:
                res.limitations.append(str(e))
                self.failures.append(f"{e.code}")
            if res.live and self.proposals is not None:
                self.proposals.propose_from_research(  # type: ignore[attr-defined]
                    listing, self.cache.facts(listing.id), simulated=res.simulated, today=today)
        else:
            self.cache.note_lookup(True)
            res.from_cache = bool(self.cache.facts(listing.id) or self.cache.contacts(listing.id))
        self._fill_from_cache(listing, res, topics, today)
        self.cache.save()
        return res

    def _fill_from_cache(self, listing: Listing, res: ResearchResult, topics: set[str], today: date) -> None:
        c = self.cache
        res.facts = c.facts(listing.id, *topics) if topics else c.facts(listing.id)
        urls = {f.evidence_url for f in res.facts}
        ev = c.evidence(listing.id)
        res.evidence = [e for u, e in ev.items() if u in urls]
        res.contacts = c.contacts(listing.id)
        res.conflicts = c.conflicts(listing.id)
        res.identity = c.identity(listing.id)
        outdated = [t for t in topics if c.age_days(listing.id, t, today) is not None
                    and not c.is_fresh(listing.id, t, today)]
        if outdated and not res.live:
            age = max(c.age_days(listing.id, t, today) or 0 for t in outdated)
            res.limitations.append(f"Some saved research ({', '.join(sorted(outdated))}) is about "
                                   f"{int(age)} days old and could not be refreshed now.")
        if any(e.simulated for e in res.evidence):
            res.simulated = True

    # ------------------------------------------------------------------------------------
    def _run(self, listing: Listing, plan: Plan, stale: set[str], conv: str, today: date,
             res: ResearchResult) -> None:
        if plan.level >= L2_OFFICIAL:
            self._official(listing, stale, conv, today, res)
        if plan.level >= L3_INDEPENDENT and res.identity != "mismatch":
            self._independent(listing, stale, conv, today, res)
        conflicts = detect_conflicts(listing, self.cache.facts(listing.id), self.cache.contacts(listing.id))
        self.cache.set_conflicts(listing.id, conflicts)

    def _official(self, listing: Listing, stale: set[str], conv: str, today: date, res: ResearchResult) -> None:
        if self.fetcher is None:
            res.limitations.append("Page retrieval isn't available right now.")
            return
        if not listing.website:
            res.limitations.append("The listing has no website, so I couldn't check the company's own site.")
            return
        try:
            start = listing.website if "://" in listing.website else "https://" + listing.website
        except Exception:  # noqa: BLE001
            return
        used = 0
        queue = [start]
        seen: set[str] = set()
        hosts = {registrable(host_of(start))}
        while queue:
            url = queue.pop(0)
            if url in seen:
                continue
            seen.add(url)
            try:
                self.budget.check_page(used)
            except ResearchBlocked:
                if used:
                    res.limitations.append("I stopped at the page limit for one research request.")
                else:
                    raise
                break
            try:
                page = self.fetcher.fetch(url)
            except (FetchError, UnsafeUrl) as e:
                code = getattr(e, "code", "unsafe_url")
                if used == 0 and "did not resolve" in str(e):
                    code = "dns"
                self.budget.record("failed", conv, 0.0, company=listing.id, why=code)
                res.limitations.append({
                    "robots_disallowed": "The company's site asks automated tools not to read that page, so I didn't.",
                    "access_restricted": "That page needs a login or is access-restricted; I don't bypass that.",
                    "dns": "The website address on the listing doesn't resolve, so the listing's website may "
                           "be out of date.",
                }.get(code, "I couldn't read one of the company's pages."))
                self.failures.append(code)
                if used == 0:
                    break
                continue
            except OSError:
                self.budget.record("failed", conv, 0.0, company=listing.id, why="network")
                res.limitations.append("I couldn't reach the company's website right now.")
                if used == 0:
                    break
                continue
            used += 1
            res.pages += 1
            res.live = True
            self.budget.record("page", conv, 0.0, company=listing.id)
            if used == 1:
                ident, _reasons = verify_identity(page, name=listing.name, website=listing.website,
                                                 city=listing.city, state=listing.region)
                res.identity = ident
                if ident == "mismatch":
                    res.limitations.append("The website's content didn't clearly match this company, so I "
                                           "didn't use it.")
                    self.cache.touch(listing.id, stale, page.retrieved_on)
                    return
            self._store_page(listing, page, stale, res, res.identity)
            if used == 1:
                for ln in candidate_pages(page, listing.website, stale, self.budget.limits.pages_per_request - 1):
                    if registrable(host_of(ln.url)) in hosts:
                        queue.append(ln.url)

    def _store_page(self, listing: Listing, page: FetchedPage, topics: set[str], res: ResearchResult,
                    identity: str) -> None:
        conf = "medium" if identity == "confirmed" else "low"
        facts = extract_facts(page, listing.id, identity=identity)
        contacts = extract_contacts(page, listing.id, listing.website, simulated=self.simulated or page.simulated)
        ev = Evidence(listing.id, page.final_url, page.title or listing.name, OFFICIAL, page.retrieved_on,
                      page.content_hash, supporting_text=safe_excerpt(page.meta_description or page.text[:240]),
                      confidence=conf, simulated=self.simulated or page.simulated)
        changed = self.cache.put_page(listing.id, listing.name, ev, facts, contacts, topics, identity)
        if changed:
            res.limitations.append("The company's website content changed since I last read it; "
                                   "I've replaced the older notes.")

    def _independent(self, listing: Listing, stale: set[str], conv: str, today: date, res: ResearchResult) -> None:
        wanted = [t for t in ("credentials", "reputation", "case_studies", "clients", "news", "leadership")
                  if t in stale]
        if not wanted:
            return
        # group into at most two searches to keep cost bounded
        groups = [wanted[:3], wanted[3:]] if len(wanted) > 3 else [wanted]
        for g in [x for x in groups if x]:
            topic = g[0]
            q = build_query(listing.name, listing.city, listing.region, topic)
            try:
                resp = self.search_provider.search(q, conv=conv, max_results=5)
            except ResearchBlocked as e:
                res.limitations.append(str(e))
                self.failures.append(e.code)
                return
            except OSError:
                self.budget.record("failed", conv, 0.0, company=listing.id, why="search")
                res.limitations.append("The web search service is unavailable right now, so I couldn't "
                                       "check independent sources.")
                self.failures.append("search_unavailable")
                return
            res.searches += resp.searches
            res.cost_usd += resp.cost_usd
            res.live = res.live or not getattr(self.search_provider, "simulated", False)
            self._ingest_hits(listing, g, resp.hits, today, res)
        self.cache.touch(listing.id, wanted, today.isoformat())

    def _ingest_hits(self, listing: Listing, topics: list[str], hits: list, today: date,
                     res: ResearchResult) -> None:
        sim = bool(getattr(self.search_provider, "simulated", False))
        kept = 0
        for h in hits:
            try:
                from .safety import check_url
                check_url(h.url, resolver=(lambda _h: ["93.184.216.34"]) if sim else None)
            except UnsafeUrl:
                continue
            text = f"{h.title} {h.snippet}"
            score, _ = identity_from_text(text, listing.name, city=listing.city, state=listing.region)
            other_state = {m for m in _STATE_RE.findall(text)} - {listing.region}
            if score < 0.75:
                continue  # not clearly this company
            host = registrable(host_of(h.url))
            if listing.website and same_site(h.url, listing.website):
                stype, conf = OFFICIAL, "medium"
            elif any(host == s or host.endswith(s) for s in _REVIEW_SITES):
                stype, conf = CUSTOMER_OPINION, "low"
            elif any(host == s for s in _SOCIAL):
                stype, conf = OFFICIAL, "low"  # self-published profile
            else:
                stype, conf = INDEPENDENT, "medium"
            if other_state and listing.region and listing.region not in text \
                    and not (listing.city and listing.city in text):
                res.limitations.append("I set aside a search result for a similarly named company in "
                                       "another state.")
                continue  # same name, different place: a namesake is not evidence about this company
            body = safe_excerpt(h.snippet or h.title)
            if not body:
                continue
            topic = _topic_for(text, topics)
            ev = Evidence(listing.id, h.url, h.title or h.url, stype, today.isoformat(),
                          _hash(h.url + body), published=h.page_age, supporting_text=body,
                          confidence=conf, simulated=sim)
            fact = ResearchFact(listing.id, topic, body, h.url, stype, today.isoformat(), conf)
            self.cache.put_page(listing.id, listing.name, ev, [fact], [], [], res.identity or "unchecked")
            kept += 1
        if kept == 0 and hits:
            res.limitations.append("None of the search results clearly referred to this exact company, "
                                   "so I didn't use them.")
        elif not hits:
            res.limitations.append("I found no independent sources for this company.")
        self._corroborate(listing.id)

    def _corroborate(self, cid: int) -> None:
        c = self.cache._co(cid)
        if not c:
            return
        by_topic: dict[str, set[str]] = {}
        for f in c["facts"]:  # type: ignore[union-attr]
            if f["source_type"] == INDEPENDENT:
                by_topic.setdefault(f["topic"], set()).add(registrable(host_of(f["evidence_url"])))
        for f in c["facts"]:  # type: ignore[union-attr]
            if f["source_type"] == INDEPENDENT and len(by_topic.get(f["topic"], ())) >= 2:
                f["verification"] = V_CORROBORATED


def _hash(s: str) -> str:
    import hashlib
    return hashlib.sha256(s.encode()).hexdigest()[:24]


def _topic_for(text: str, topics: list[str]) -> str:
    low = text.lower()
    rules = (("credentials", ("certif", "cfre", "member", "accredit", "afp")),
             ("reputation", ("review", "testimonial", "rating", "stars")),
             ("case_studies", ("campaign", "raised", "case study", "$")),
             ("news", ("announce", "news", "press", "named", "appoint")),
             ("leadership", ("founder", "president", "principal", "ceo", "partner")),
             ("clients", ("client", "nonprofit", "foundation", "university")))
    for t, keys in rules:
        if t in topics and any(k in low for k in keys):
            return t
    return topics[0]


def detect_conflicts(listing: Listing, facts: list[ResearchFact], contacts: list[PublicContact]
                     ) -> list[Conflict]:
    out: list[Conflict] = []
    titles: dict[str, set[tuple[str, str]]] = {}
    for f in facts:
        if f.topic == "leadership":
            d = f.extra_dict()
            if d.get("name"):
                titles.setdefault(d["name"].lower(), set()).add((d.get("title", ""), f.evidence_url))
    for name, vals in titles.items():
        if len({t.lower() for t, _ in vals}) > 1:
            out.append(Conflict(listing.id, "leadership", sorted(vals), f"Different titles are published for {name.title()}."))
    amounts: dict[str, set[str]] = {}
    for f in facts:
        if f.topic == "pricing":
            for m in re.findall(r"\$\s?\d[\d,]*+(?!\s?(?:million|billion|M\b|B\b))", f.text):
                amounts.setdefault(re.sub(r"[\s,]", "", m), set()).add(f.evidence_url)
    if len(amounts) > 1 and len({u for us in amounts.values() for u in us}) > 1:
        out.append(Conflict(listing.id, "pricing", [(a, sorted(u)[0]) for a, u in amounts.items()],
                            "Different price figures appear on different pages."))
    phones = {c.value: c.url for c in contacts if c.kind == "phone"}
    if len(phones) > 1:
        out.append(Conflict(listing.id, "contact", list(phones.items()),
                            "More than one phone number is published; they may be different offices."))
    addr_states = {s for c in contacts if c.kind == "address" for s in _STATE_RE.findall(c.value)}
    if addr_states and listing.region and listing.region not in addr_states and not re.search(r"\b[A-Z]{2}\b", listing.region):
        out.append(Conflict(listing.id, "location", [(listing.region, listing.url), (", ".join(sorted(addr_states)), "")],
                            "The published address is in a different state than the AltruList listing."))
    return out


_AGGREGATOR = ("linkedin.com", "facebook.com", "twitter.com", "x.com", "instagram.com", "youtube.com",
               "yelp.com", "wikipedia.org", "indeed.com", "glassdoor.com", "bbb.org", "clutch.co",
               "upwork.com", "reddit.com", "quora.com", "medium.com", "afpglobal.org")


def discover_external(service: ResearchService, category: str, region: str, conv: str,
                      listings: list[Listing], leads: object, today: date) -> list[object]:
    """Find relevant providers NOT in the directory. The query contains only a generic service
    category and a state-level region, never anything else the customer said. Results are recorded
    as external leads (never as members) for Letitia's future recruitment pipeline."""
    from .shared import ExternalLead
    q = f"{category} consultants for nonprofits {region}".strip()
    resp = service.search_provider.search(q, conv=conv, max_results=6)
    sim = bool(getattr(service.search_provider, "simulated", False))
    known = {registrable(host_of(x.website)) for x in listings if x.website}
    out = []
    for h in resp.hits:
        dom = registrable(host_of(h.url))
        if not dom or dom in known or any(dom == a or dom.endswith(a) for a in _AGGREGATOR):
            continue
        name = re.split(r"\s[|\-–—:]\s", h.title)[0].strip()[:80]
        if not name or has_injection_text(h.title):
            continue
        lead = ExternalLead(name, f"https://{host_of(h.url)}/", h.url, category, region,
                            today.isoformat(), "relevant to an unmet directory request", simulated=sim)
        leads.record(lead, listings)  # type: ignore[attr-defined]  # dedupes by domain and name
        out.append(lead)
    service.budget.record("external", conv, resp.cost_usd, found=len(out))
    return out


def has_injection_text(t: str) -> bool:
    from .safety import has_injection
    return has_injection(t)
