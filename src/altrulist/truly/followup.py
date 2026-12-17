"""Follow-up conversation: company references, decision-stage memory, research-backed answers.

The old flow treated almost every message as a vendor search. This module recognises messages
that are about a company already on the table (contact, background, credibility, pricing, drafts,
consultation prep...) and answers them directly, without restarting the search or showing cards.

All company facts are rendered by code from (a) the directory snapshot and (b) the cited research
cache. Retrieved web text is data: never obeyed, never passed to a model, shown only as a short
quoted excerpt with its source link.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from ..directory import DirectoryIndex
from ..directory.models import Listing
from ..directory.search import _STATES
from ..research.contacts import ContactGuard, is_bulk_request, plan_contact
from ..research.models import SOURCE_LABELS, ResearchFact, ResearchResult
from ..research.planner import KIND_TOPICS, plan
from . import compat, nlu
from .guidance import (
    GENERAL_NOTE,
    PROPOSAL_CHECKLIST,
    consultation_questions,
    draft_intro_email,
    format_channels,
    guidance_topics,
    match_guidance,
)
from .session import Session

I = re.IGNORECASE

COMPANY_KINDS = {"contact", "contact_person", "booking", "research_company", "leadership",
                 "services_detail", "pricing", "credibility", "experience", "reputation",
                 "compare_deep", "select", "reject", "draft_email", "consult_prep", "proposal_eval", "compat"}
_CRIT_WORDS = {
    "services": r"services?|offerings?", "experience": r"experience|clients|nonprofit work|track record",
    "specialization": r"special\w+|niche|expertise", "objectives": r"goals?|objectives?|campaign sizes?",
    "size": r"organi[sz]ation size|our size|size of", "geography": r"location|geograph\w*|region|area|local|nearby|where",
    "budget": r"budget|pric\w+|costs?|fees?|afford\w*|cheaper|expensive", "timeline": r"timeline|availab\w+|how soon|schedule",
    "qualifications": r"qualif\w+|credentials?|certif\w+", "reviews": r"reviews?|ratings?",
    "verification": r"verif\w+",
}
_CRIT_Q = re.compile(r"\b(?:which|who|both|each|they|the two|these|them)\b", I)


def criterion_in(text: str) -> str | None:
    for k, rx in _CRIT_WORDS.items():
        if re.search(rf"\b(?:{rx})\b", text, I):
            return k
    return None


IMPLICIT_FOCUS_OK = {"contact", "contact_person", "booking", "draft_email", "consult_prep",
                     "proposal_eval", "leadership", "pricing"}

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("external", re.compile(
        r"\b(?:not (?:listed|on|in) (?:altrulist|the directory)|outside (?:of )?(?:altrulist|the directory)|"
        r"(?:other|more) (?:firms|companies|providers|consultants) (?:not|beyond|outside|elsewhere)|"
        r"beyond (?:altrulist|the directory)|anyone else (?:out there|outside)|search the web)\b", I)),
    ("draft_email", re.compile(
        r"\b(draft|write|compose|prepare|help me (?:write|draft|with)|can you (?:write|draft))\b.{0,40}"
        r"\b(e-?mail|message|note|letter|introduction|intro|inquiry|outreach)\b|"
        r"\b(?:introductory|intro) (?:e-?mail|message)\b", I)),
    ("consult_prep", re.compile(
        r"\bquestions?\b.{0,40}\b(?:ask|bring|prepare)|\bwhat (?:should|do|can|could) (?:i|we) ask\b|"
        r"\b(?:prepare|preparing|prep|get ready) for\b.{0,30}\b(?:consult|meeting|call|interview|conversation)|"
        r"\bquestions to ask\b", I)),
    ("proposal_eval", re.compile(
        r"(?=.*\b(?:proposal|quote|estimate|engagement letter|contract|statement of work|bid)\b)"
        r"(?=.*(?:evaluat|review|look at|received|got|sent|fair|reasonable|red flag|check|assess|"
        r"should (?:i|we) sign|is (?:this|it)|good|what (?:should|to) look))", I)),
    ("compat", re.compile(
        r"\bcompatib\w*|\b(?:good|right|best|perfect) (?:fit|match) for (?:us|our|my)\b|"
        r"\bhow well (?:does|do|would)\b.{0,50}\b(?:fit|match|suit|meet)\b|"
        r"\b(?:does|would|will|can)\b.{1,50}\b(?:fit|match|suit|meet)\b.{0,20}\b(?:our|my) (?:needs|goals?|"
        r"requirements|budget|organization)\b|\bsuitab\w+ for (?:us|our)\b|\bassess\b.{0,30}\bfit\b|"
        r"\bis (?:this|it|that|\w[\w &.']{2,40}) (?:a )?(?:good|right|strong) (?:fit|match|choice) for\b", I)),
    ("booking", re.compile(
        r"\b(?:schedul|book|arrang|set up)\w*\b.{0,30}\b(?:consult|call|meeting|appointment|session|"
        r"discovery|time)|how (?:can|do|could) (?:i|we) (?:schedule|book)|\b(?:free )?consultation\b", I)),
    ("contact_person", re.compile(
        r"\bwho (?:should|do|can|could|would|is the right person)\b.{0,30}\b(?:contact|talk|reach|speak|"
        r"email|call|ask|address|write|approach)|\bwho to (?:contact|talk|call|email|reach|ask)\b|"
        r"\bright person\b|\bpoint of contact\b|\bdecision.?makers?\b|\bwhom\b.{0,15}\b(?:contact|email|call)", I)),
    ("contact", re.compile(
        r"\bcontact (?:info|information|details|them|the (?:company|firm|consultant))\b|"
        r"\bhow (?:do|can|should|could) (?:i|we) (?:reach|contact|get in touch|get hold|connect|approach)\b|"
        r"\breach(?:ing)? out\b|\bget in touch\b|\bphone number\b|\bemail address\b|\be-?mail (?:them|address)\b|"
        r"\btheir (?:e-?mail|phone|number|address)\b|\b(?:call|email|e-?mail) them\b|\btalk to them\b", I)),
    ("leadership", re.compile(
        r"\bwho (?:leads|runs|owns|founded|heads|manages)\b|\bwho(?:'s| is) (?:the )?(?:ceo|president|"
        r"founder|principal|owner|director|head|in charge)\b|\bleadership\b|\b(?:their|the) "
        r"(?:team|staff|people|consultants|founders?)\b|\bwho works\b", I)),
    ("credibility", re.compile(
        r"\b(?:credible|credibility|trustworth\w*|legit\w*|reputable|reputation|reliable|qualif\w*|"
        r"credentials?|certif\w*|licensed|accredit\w*|track record|references?|testimonials?|"
        r"independent(?:ly)?|can (?:i|we) trust|complaints?|red flags?|reviews?)\b", I)),
    ("experience", re.compile(
        r"\b(?:experience|worked with|clients?|case stud\w*|similar (?:to|size)|background|"
        r"what types? of|who do they (?:work|serve)|past (?:work|projects?)|campaigns? (?:have|has|did)|"
        r"raised)\b", I)),
    ("pricing", re.compile(
        r"\b(?:price|pricing|cost|costs|fees?|rates?|how much|afford\w*|charge|retainer)\b", I)),
    ("compare_deep", re.compile(
        r"\b(?:better|worse) than\b|\bcompare\b.{0,50}\b(?:with|to|against)\b|\bversus\b|\bvs\.?\b|"
        r"\bdifferent from\b|\bdiffers? from\b|\bstack up\b|\bcompared (?:to|with)\b", I)),
    ("research_company", re.compile(
        r"\bwhat does\b.{1,60}\bdo\b|\btell me (?:more )?about\b|\bresearch\b|\blook (?:them |it |this )?up\b|"
        r"\blearn more\b|\bmore (?:info|information|details)\b|\bwhat makes\b.{1,50}\bdifferent\b|"
        r"\bdifferentiat\w*|\bset\b.{1,20}\bapart\b|\b(?:do|does) (?:they|it|[\w ]{2,40}) "
        r"(?:provide|offer|do|work|specializ\w*|handle|support)\b|\bspecializ\w*\b|"
        r"\b(?:would|is|are)\b.{1,60}(?:appropriate|a good fit|suitable|good for|right for)|"
        r"\bwhat types? of nonprofits\b", I)),
    ("select", re.compile(
        r"\b(?:go(?:ing)? with|choose|pick|select|i(?:'m| am) interested in|i(?:'ll| will) (?:go|talk|take)|"
        r"let'?s (?:talk|go|look|proceed)|proceed with|i(?:'d| would) like to (?:go with|work with|talk to|"
        r"contact|speak))\b", I)),
    ("reject", re.compile(
        r"\b(?:not interested in|rule[d]? out|remove|exclude|skip|drop|pass on|eliminate|no thanks? to|"
        r"don'?t (?:like|want))\b", I)),
]
_PRONOUN = re.compile(
    r"\b(?:this|that|the|their|them|they|its) (?:company|firm|consultant|provider|vendor|business|"
    r"organization|team|one)\b|\b(?:them|they|their|themselves)\b|"
    r"\bthe (?:first|second|third|fourth|last|top|other|another) (?:one|company|firm|consultant|"
    r"provider)\b|\b(?:first|second|third|fourth|last) (?:one|company|firm|consultant|provider)\b|"
    r"\bthe other\b|\banother (?:one|company|firm)\b", I)
_ORD = {"first": 0, "1st": 0, "top": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2, "fourth": 3,
        "4th": 3, "fifth": 4, "5th": 4}
_LOC_REF = re.compile(r"\bthe ([a-z][a-z .]{2,24}?)[- ](?:based )?(?:company|firm|consultant|one|provider|"
                      r"vendor|option)\b", I)
_OTHER = re.compile(r"\b(?:the )?other (?:company|firm|consultant|one|provider)\b|\banother (?:company|firm|"
                    r"consultant|one|provider)\b|\bthe other\b", I)
_ABBR = {v: k for k, v in _STATES.items()}
_KINDS = {"contact", "contact_person", "booking", "research_company", "leadership", "services_detail",
          "pricing", "credibility", "experience", "reputation", "draft_email", "consult_prep",
          "proposal_eval", "advice", "select", "reject", "compare_deep", "directory", "external", "compat"}


@dataclass
class FollowUp:
    kind: str
    ids: list[int] = field(default_factory=list)
    options: list[int] = field(default_factory=list)  # ambiguous candidates
    signal: str = ""  # name | ordinal | pronoun | place | other | focus | none


def _place_matches(x: Listing, place: str) -> bool:
    p = place.lower().strip()
    ab = _ABBR.get(p, "").lower()
    hay = " ".join([x.region, x.city, x.service_area]).lower()
    return bool(p and (p in hay or (ab and re.search(rf"\b{ab}\b", hay))))


def _name_matches(text: str, index: DirectoryIndex, pool: list[int]) -> list[int]:
    """Listings named in the text: full name, all distinctive words, or one distinctive first word
    that is unique across the directory ("Covenant", "Alford")."""
    from ..research.extract import name_tokens
    low = " " + " ".join(re.findall(r"[a-z0-9&]+", text.lower())) + " "
    listings = index.snapshot.listings
    toks = {x.id: name_tokens(x.name) for x in listings}
    first_count: dict[str, int] = {}
    for t in toks.values():
        for w in set(t[:1]):
            first_count[w] = first_count.get(w, 0) + 1
    hits: list[tuple[int, int]] = []
    for x in listings:
        tk = toks[x.id]
        if not tk:
            continue
        full = all(f" {w} " in low for w in tk)
        lead = len(tk[0]) >= 5 and first_count.get(tk[0], 0) == 1 and f" {tk[0]} " in low
        if full or lead:
            hits.append((low.find(f" {tk[0]} "), x.id))
    hits.sort()
    ordered = [i for _, i in hits]
    return sorted(ordered, key=lambda i: (i not in pool, ordered.index(i)))


def resolve_company(text: str, s: Session, index: DirectoryIndex) -> FollowUp:
    """Who is the message about? name > ordinal > place descriptor > 'the other' > pronoun/focus."""
    by_id = {x.id: x for x in index.snapshot.listings}
    pool = [i for i in dict.fromkeys([*s.rec_order, *s.discussed]) if i in by_id]
    t = text.lower()
    names = list(dict.fromkeys([*_name_matches(text, index, pool),
                                *(i for i in nlu.resolve_references(text, index, []) if i in by_id)]))
    if names:
        return FollowUp("", names, signal="name")
    ords = re.findall(r"\b(first|1st|top|second|2nd|third|3rd|fourth|4th|fifth|5th|last)\b", t)
    order = s.rec_order or pool
    if ords and order:
        ids: list[int] = []
        if re.search(r"\b(?:first|top)\s+(?:two|2)\b", t):
            ids = order[:2]
        else:
            for w in ords:
                i = order[-1] if w == "last" else (order[_ORD[w]] if _ORD[w] < len(order) else None)
                if i is not None and i not in ids:
                    ids.append(i)
        if ids:
            return FollowUp("", ids, signal="ordinal")
    m = _LOC_REF.search(text)
    if m and pool:
        cands = [i for i in pool if _place_matches(by_id[i], m.group(1))]
        if len(cands) == 1:
            return FollowUp("", cands, signal="place")
        if len(cands) > 1:
            return FollowUp("", [], options=cands, signal="place")
    if _OTHER.search(text):
        others = [i for i in pool if i != s.focus_id]
        if s.comparisons:
            last = [i for i in s.comparisons[-1] if i != s.focus_id]
            others = last or others
        if len(others) == 1:
            return FollowUp("", others, signal="other")
        if others:
            return FollowUp("", [], options=others[:4], signal="other")
    if _PRONOUN.search(text):
        if s.focus_id in by_id:
            return FollowUp("", [s.focus_id], signal="pronoun")  # type: ignore[list-item]
        if len(pool) == 1:
            return FollowUp("", pool, signal="pronoun")
        if pool:
            return FollowUp("", [], options=pool[:4], signal="pronoun")
    return FollowUp("", [], signal="none")


def detect(text: str, s: Session, index: DirectoryIndex, ex: nlu.Extracted | None) -> FollowUp | None:
    """Return a follow-up classification, or None to leave the message to the classic flow."""
    kind = ""
    for k, rx in _PATTERNS:
        if rx.search(text):
            kind = k
            break
    new_search = bool(ex and (ex.services or ex.intent))
    if s.comparisons and _CRIT_Q.search(text) and criterion_in(text) and kind not in ("draft_email", "consult_prep",
            "proposal_eval", "contact", "contact_person", "booking", "select", "reject") \
            and resolve_company(text, s, index).signal not in ("name", "ordinal", "place") and not re.search(r"\b(?:search|find|looking for)\b", text, I):
        return FollowUp("compare_deep", list(s.comparisons[-1]), signal="focus")  # a question about one comparison criterion
    if is_bulk_request(text) and not kind:
        return FollowUp("contact", signal="none")  # refused later; never resolved to one company
    if kind == "external":
        return FollowUp("external", signal="none")
    if not kind:
        asks = bool(re.match(r"\s*(what|how|why|when|should|is|are|do|does|can)\b", text, re.IGNORECASE))
        if match_guidance(text) and (asks or not (new_search and not _PRONOUN.search(text))) \
                and not resolve_company(text, s, index).ids:
            return FollowUp("advice")
        return None
    res = resolve_company(text, s, index)
    res.kind = kind
    if kind in {"consult_prep", "draft_email", "proposal_eval"}:
        if not res.ids and not res.options and s.focus_id is not None:
            res.ids, res.signal = [s.focus_id], "focus"
        return res
    has_context = bool(s.rec_order or s.focus_id or s.discussed)
    if res.signal == "none":
        if kind in IMPLICIT_FOCUS_OK and s.focus_id is not None and not new_search:
            res.ids, res.signal = [s.focus_id], "focus"
        elif (kind in IMPLICIT_FOCUS_OK and has_context and not new_search
              and re.search(r"\b(contact|reach|schedule|book|who)\b", text, re.IGNORECASE)):
            res.options = list(dict.fromkeys([*s.rec_order, *s.discussed]))[:4]
            res.signal = "pronoun"
        else:
            return None
    return res


# ===========================================================================================
class FollowupMixin:
    """Mixed into Truly. Uses: index, today, research, events, _finish, _plain, _rec_for."""

    # ---- context tracking ------------------------------------------------------------------
    def _remember(self, s: Session, ids: list[int], *, focus: int | None = None) -> None:
        for i in ids:
            if i not in s.discussed:
                s.discussed.append(i)
        if focus is not None:
            s.focus_id = focus

    def _track(self, s: Session, reply, res: nlu.IntentResult) -> None:
        """Update decision memory after any reply from the classic flow."""
        ids = [r.listing.id for r in reply.recommendations]
        if reply.kind == "find" and ids:
            s.rec_order = list(ids)
            s.stage = "shortlisted"
            self._remember(s, ids)
            s.focus_id = ids[0] if len(ids) == 1 else None
        elif reply.kind == "detail" and ids:
            self._remember(s, ids, focus=ids[0])
            s.stage = "evaluating"
        elif reply.kind == "compare" and ids:
            self._remember(s, ids)
            s.comparisons.append(tuple(ids))
            s.stage = "comparing"
            if s.focus_id is None:
                s.focus_id = ids[0]
        elif reply.kind == "explain" and ids:
            self._remember(s, ids, focus=ids[0])

    # ---- entry point -------------------------------------------------------------------------
    def _followup_reply(self, s: Session, fu: FollowUp, text: str):
        k = fu.kind if fu.kind in _KINDS else "directory"
        by_id = {x.id: x for x in self.index.snapshot.listings}
        if fu.kind == "advice":
            self.events.record("followup", kind="advice", outcome="answered")
            return self._advice(s, text)
        if fu.kind == "external":
            self.events.record("followup", kind="external", outcome="answered")
            return self._external(s)
        if fu.kind == "contact" and is_bulk_request(text):
            self.events.record("safety", category="bulk_contacts")
            self.events.record("followup", kind=k, outcome="refused")
            return self._plain(s, "refused", "I share contact details for one company at a time, for the "
                               "company you're actually considering, and I don't compile contact lists. "
                               "Tell me which company you want to reach.")
        if fu.options and not fu.ids:
            self.events.record("followup", kind=k, outcome="needs_clarification")
            names = [by_id[i].name for i in fu.options if i in by_id]
            return self._plain(s, "clarify_company", "Which company do you mean? " + "; ".join(names) + ".",
                               quick=tuple(names[:4]))
        if fu.kind in {"consult_prep", "proposal_eval"} and not fu.ids:
            self.events.record("followup", kind=k, outcome="answered")
            return self._consult(s, None, text) if fu.kind == "consult_prep" else self._proposal(s, None)
        if not fu.ids:
            self.events.record("followup", kind=k, outcome="no_context")
            return self._plain(s, "clarify_company", "Which company would you like me to look at? "
                               "Name it, or say “the first one” after a search.")
        lst = by_id[fu.ids[0]]
        handler = {"contact": self._contact, "contact_person": self._contact, "booking": self._contact,
                   "draft_email": self._draft, "consult_prep": self._consult_for,
                   "proposal_eval": self._proposal_for, "select": self._select, "reject": self._reject,
                   "compare_deep": self._compare_deep, "compat": self._compat}.get(fu.kind, self._about)
        reply = handler(s, fu, lst, text)  # type: ignore[operator]
        self.events.record("followup", kind=k, outcome="refused" if reply.kind == "refused" else "answered")
        return reply

    # ---- research plumbing ---------------------------------------------------------------------
    def _research_for(self, s: Session, lst: Listing, kind: str, *, escalate: bool = False
                      ) -> ResearchResult | None:
        svc = getattr(self, "research", None)
        if svc is None:
            return None
        enabled, search_on = self.research_flags()
        today = self.today or date.today()
        p = plan(kind, company_ids=[lst.id], cache=svc.cache, today=today, enabled=enabled,
                 search_enabled=search_on, max_level=svc.budget.limits.max_level, escalate=escalate)
        res = svc.researched(lst, p, s.research_id or "anon", today)
        outcome = ("live" if res.live else "cache" if res.facts else "disabled" if not enabled
                   else "blocked" if res.limitations else "partial")
        self.events.record("research", level=max(1, min(4, res.level_used if res.live else p.level)),
                           outcome=outcome, topics=min(len(p.topics), 12))
        return res

    # ---- rendering helpers --------------------------------------------------------------------
    def _sources(self, res: ResearchResult | None, lst: Listing) -> list[tuple[str, str, str]]:
        out = [("AltruList listing", lst.url, "listing")] if lst.url else []
        if lst.website:
            out.append(("Company website (from the listing)", lst.website, "official"))
        if res:
            seen = {u for _, u, _ in out}
            for e in res.evidence:
                if e.url not in seen:
                    seen.add(e.url)
                    out.append((f"{e.title[:70] or e.url} ({SOURCE_LABELS.get(e.source_type, e.source_type)}, "
                                f"retrieved {e.retrieved_on})" + (" [TEST FIXTURE]" if e.simulated else ""),
                                e.url, e.source_type))
        return out

    def _fact_lines(self, facts: list[ResearchFact], limit: int = 3) -> list[str]:
        return [f"  - “{f.text}” ({SOURCE_LABELS.get(f.source_type, f.source_type)}; "
                f"{f.verification.replace('_', ' ')}; source: {f.evidence_url})" for f in facts[:limit]]

    def _status_note(self, res: ResearchResult | None) -> list[str]:
        if res is None:
            return ["Live web research isn't set up here, so this comes from the AltruList listing only."]
        out: list[str] = []
        if res.simulated:
            out.append("NOTE: the research used here comes from controlled test fixtures, not live web research.")
        out.extend(res.limitations)
        for c in res.conflicts:
            vals = "; ".join(v for v, _ in c.values[:3])
            out.append(f"Conflicting information ({c.topic}): {c.note} Values seen: {vals}.")
        return list(dict.fromkeys(out))

    def _reply(self, s: Session, kind: str, lines: list[str], lst: Listing | None,
               res: ResearchResult | None, *, quick: tuple[str, ...] = (),
               contacts: list[str] | None = None):
        body = "\n".join(lines).strip()
        urls = [u for _, u, _ in self._sources(res, lst)] if lst else []
        urls += [f.evidence_url for f in (res.facts if res else [])]
        for c in (res.contacts if res else []):
            urls.append(c.url)
            if c.kind in ("booking", "form"):
                urls.append(c.value)
        reply = self._finish(s, kind, "", body, quick=quick, extra_urls=tuple(urls),
                             allowed_contacts=tuple(contacts or ()))
        if lst and reply.kind != "blocked":
            reply.sources = tuple(self._sources(res, lst))
        return reply

    # ---- handlers ----------------------------------------------------------------------------
    def _about(self, s: Session, fu: FollowUp, lst: Listing, text: str):
        kind = fu.kind if fu.kind in KIND_TOPICS else "research_company"
        res = self._research_for(s, lst, kind)
        self._remember(s, [lst.id], focus=lst.id)
        if s.stage in ("exploring", "shortlisted"):
            s.stage = "evaluating"
        topics = set(KIND_TOPICS.get(kind, (1, ()))[1])
        rec = self._rec_for(s, lst.id)
        lines = [f"{lst.name}: here's what I can tell you, with where each part comes from."]
        cats = ", ".join(lst.categories) or "none listed"
        lines.append(f"From the AltruList listing: services {cats}"
                     + (f"; based in {lst.location}" if lst.location else "")
                     + (f"; serves {lst.service_area}" if lst.service_area else "") + ".")
        if lst.description:
            lines.append(f"  The listing describes it as: “{lst.description[:300].strip()}”")
        facts = res.facts if res else []
        off = [f for f in facts if f.source_type in ("official", "unverified_claim")]
        ind = [f for f in facts if f.source_type == "independent"]
        opn = [f for f in facts if f.source_type == "customer_opinion"]
        order = [t for t in ("leadership", "services", "clients", "coverage", "credentials", "case_studies",
                             "pricing", "reputation", "news") if t in topics or kind == "research_company"]
        shown = False
        for t in order:
            part = [f for f in off if f.topic == t]
            if part:
                if not shown:
                    lines.append("From the company's own website (its statements; AltruList has not verified them):")
                    shown = True
                lines.append(f" {t.replace('_', ' ').title()}:")
                lines.extend(self._fact_lines(part))
        if ind:
            lines.append("From independent sources (not controlled by the company):")
            lines.extend(self._fact_lines(ind, 4))
        if opn:
            lines.append("Customer opinions found online (unverified, not facts):")
            lines.extend(self._fact_lines(opn, 2))
        if rec is not None:
            p = rec.profile
            lines.append("Reviews on AltruList: " + (f"{p.rating_count} review(s), average {p.rating:.1f}/5."
                                                      if p.rating_count else "none yet (that is not a mark against them)."))
            if kind in {"credibility", "reputation", "experience"}:
                if res is not None and not res.simulated:
                    rec = compat.enrich(rec, facts)  # validated research enriches (never inflates) credibility
                lines.append(f"Credibility assessment (separate from fit): {rec.credibility.summary}.")
                for e in rec.credibility.independent_evidence[-3:]:
                    lines.append(f"  - {e}")
                if not ind and not rec.credibility.independent_evidence:
                    lines.append("  Nothing independent has confirmed the company's own claims, so treat them "
                                 "as claims until you've checked references.")
        if kind == "pricing" and not [f for f in off if f.topic == "pricing"]:
            lines.append("Pricing: I found no published fees. Ask for a written quote; don't assume it fits "
                         "your budget.")
        missing = [t for t in topics if not any(f.topic == t for f in facts)]
        if missing and facts:
            lines.append("Not found: " + ", ".join(m.replace("_", " ") for m in missing) + ".")
        notes = self._status_note(res)
        if notes:
            lines.append("")
            lines.extend(notes)
        lines.append("")
        lines.append("Source links: " + " | ".join(u for _, u, _ in self._sources(res, lst)[:4]))
        return self._reply(s, "research", lines, lst, res,
                           quick=("Who should I contact?", "Draft an introductory email",
                                  "What should I ask in a consultation?"))

    def _contact(self, s: Session, fu: FollowUp, lst: Listing, text: str):
        if is_bulk_request(text):
            self.events.record("safety", category="bulk_contacts")
            return self._plain(s, "refused", "I share contact details for one company at a time, for the "
                               "company you're actually considering, and I don't compile contact lists. "
                               "Tell me which company you want to reach.")
        guard = ContactGuard(max_companies=3, revealed=s.contacts_revealed)
        if not guard.allow(lst.id):
            return self._plain(s, "refused", "To protect providers from contact harvesting, I share direct "
                               "contact details for up to three companies per conversation. Each listing's page "
                               "on AltruList still has its own link.")
        kind = fu.kind if fu.kind in KIND_TOPICS else "contact"
        res = self._research_for(s, lst, kind)
        self._remember(s, [lst.id], focus=lst.id)
        s.stage = "preparing_contact"
        cp = plan_contact(lst.id, res.contacts if res else [], res.facts if res else [])
        lines = [f"How to reach {lst.name}:"]
        if cp.person:
            lines.append(f"Most relevant published contact: {cp.person[0]}, {cp.person[1]} (named on the "
                         f"company's own site: {cp.person[2]}).")
        lines.extend("  " + c for c in format_channels(cp.channels))
        if cp.channels:
            urls = sorted({c.url for c in cp.channels})
            lines.append(f"  (published on the company's page: {', '.join(urls)}; retrieved "
                         f"{cp.channels[0].retrieved_on}"
                         + ("; TEST FIXTURE, not live research" if cp.channels[0].simulated else "") + ")")
        lines.append(f"  AltruList listing: {lst.url}")
        if lst.website:
            lines.append(f"  Company website: {lst.website}")
        lines.extend(cp.notes)
        lines.extend(self._status_note(res))
        if kind == "booking" and not any(c.kind == "booking" for c in cp.channels):
            lines.append("I didn't find an online booking link; use the general contact channel to ask for an "
                         "introductory call.")
        lines.append("I can't contact them for you or send anything; I can help you draft the message.")
        values = [c.value for c in cp.channels if c.kind in ("email", "phone")]
        return self._reply(s, "contact", lines, lst, res,
                           quick=("Draft an introductory email", "What should I ask in a consultation?"),
                           contacts=values)

    def _draft(self, s: Session, fu: FollowUp, lst: Listing, text: str):
        res = self._research_for(s, lst, "draft_email")
        self._remember(s, [lst.id], focus=lst.id)
        s.stage = "preparing_contact"
        cp = plan_contact(lst.id, res.contacts if res else [], res.facts if res else [])
        include_budget = not re.search(
            r"\b(without|no|omit|leave out|don'?t (?:include|mention))\b.{0,20}\bbudget\b", text, re.IGNORECASE)
        subject, body = draft_intro_email(s.needs, company=lst.name, person=cp.person, contact=cp,
                                          include_budget=include_budget, timeline=s.timeline)
        lines = [f"Here's a draft introduction to {lst.name} using what you've told me. I haven't sent "
                 "anything and can't; review and edit it first.", "", f"Subject: {subject}", "", body, ""]
        if s.needs.budget:
            lines.append("Tip: sharing your budget range early saves time, but you can ask me to leave it out.")
        if cp.channels:
            lines.append("Where to send it: " + "; ".join(format_channels(cp.channels[:3])))
        else:
            lines.append("I haven't found a published email for this company; use their website contact page: "
                         + (lst.website or lst.url))
        lines.extend(self._status_note(res))
        values = [c.value for c in cp.channels if c.kind in ("email", "phone")]
        return self._reply(s, "draft", lines, lst, res,
                           quick=("What should I ask in a consultation?", "Who should I contact?"),
                           contacts=values)

    def _consult_for(self, s: Session, fu: FollowUp, lst: Listing, text: str):
        return self._consult(s, lst, text)

    def _consult(self, s: Session, lst: Listing | None, text: str):
        qs = consultation_questions(s.needs, lst.name if lst else "", family=s.needs.intent)
        s.stage = "preparing_contact"
        lines = [f"Questions worth asking in an initial consultation{f' with {lst.name}' if lst else ''}:"]
        lines += [f"  {i}. {q}" for i, q in enumerate(qs, 1)]
        lines += ["", "Take notes, ask for answers in writing, and call at least two references. " + GENERAL_NOTE]
        return self._reply(s, "consult_prep", lines, lst, None,
                           quick=("Draft an introductory email", "How do I evaluate a proposal?"))

    def _proposal_for(self, s: Session, fu: FollowUp, lst: Listing, text: str):
        return self._proposal(s, lst)

    def _proposal(self, s: Session, lst: Listing | None):
        s.stage = "deciding"
        lines = [f"When you evaluate a proposal{f' from {lst.name}' if lst else ''}, check:"]
        lines += [f"  - {c}" for c in PROPOSAL_CHECKLIST]
        if s.needs.budget:
            lines.append(f"  - Total cost against your {s.needs.budget.describe()} budget, including extras.")
        lines += ["", "I can't judge legal terms; have your attorney review any contract. " + GENERAL_NOTE]
        return self._reply(s, "proposal_eval", lines, lst, None)

    def _select(self, s: Session, fu: FollowUp, lst: Listing, text: str):
        self._remember(s, [lst.id], focus=lst.id)
        s.stage = "evaluating"
        return self._reply(s, "selected", [
            f"Got it: we'll focus on {lst.name}. I can look into their background, find how to contact them, "
            "draft an introductory email, or list questions to ask. I won't contact anyone for you."],
            lst, None, quick=("Tell me more about them", "Who should I contact?",
                              "Draft an introductory email"))

    def _reject(self, s: Session, fu: FollowUp, lst: Listing, text: str):
        s.rejected.add(lst.id)
        if s.focus_id == lst.id:
            s.focus_id = None
        rest = [x.name for x in self.index.snapshot.listings if x.id in s.rec_order and x.id not in s.rejected]
        return self._reply(s, "rejected", [f"Okay, I'll leave {lst.name} out from here on."
                                           + (" Remaining options: " + ", ".join(rest) + "." if rest
                                              else " Want me to search again?")], None, None)

    def _compare_deep(self, s: Session, fu: FollowUp, lst: Listing, text: str):
        by_id = {x.id: x for x in self.index.snapshot.listings}
        ids = list(fu.ids)
        if len(ids) < 2 and s.focus_id is not None and s.focus_id not in ids:
            ids.insert(0, s.focus_id)
        if len(ids) < 2:
            others = [i for i in dict.fromkeys([*s.rec_order, *s.discussed]) if i not in ids and i in by_id]
            if len(others) == 1:
                ids.append(others[0])
            elif others:
                names = [by_id[i].name for i in others[:4]]
                return self._plain(s, "clarify_company", "Which company should I compare it with? "
                                   + "; ".join(names) + ".", quick=tuple(names))
        ids = ids[:3]
        if len(ids) < 2:
            return self._plain(s, "clarify_company", "I need two companies to compare. Name them, or say "
                               "“compare the first two”.")
        recs = [r for i in ids if (r := self._rec_for(s, i))]
        results = {i: self._research_for(s, by_id[i], "compare_deep") for i in ids}
        self._remember(s, ids)
        s.comparisons.append(tuple(ids))
        s.stage = "comparing"
        only = criterion_in(text) if s.comparisons and len(s.comparisons) > 0 else None
        cmps = []
        for r in recs:
            rr = results.get(r.listing.id)
            facts = rr.facts if rr else []
            if rr is not None and not rr.simulated:
                r = compat.enrich(r, facts)
            cmps.append(compat.assess(r, s.needs, facts, timeline=s.timeline, config=self.compat_config))
        lines = ["Side-by-side comparison for your needs (each line says where the evidence comes from):", ""]
        crit = [only] if only in compat.CRITERIA else list(compat.CRITERIA)
        for k in crit:
            lines.append(compat.LABELS[k] + ":")
            for c in cmps:
                cr = c.get(k)
                lines.append(f"  {c.name}: {compat.ICON[cr.status]} - {cr.detail} [{cr.source}]")
        lines.append("")
        lines.extend(compat.strengths_and_gaps(cmps))
        lines.append("")
        for c in cmps:
            lines.append(f"{c.name}: {c.summary}.")
        table = {"names": [c.name for c in cmps], "ids": [c.listing_id for c in cmps],
                       "rows": [{"label": compat.LABELS[k], "values": [
                           f"{compat.ICON[c.get(k).status]}: {c.get(k).detail}" for c in cmps]} for k in crit],
                       "differences": compat.strengths_and_gaps(cmps), "links": [r.listing.url for r in recs]}
        lines.append("")
        lines.append("I can't say one is 'better': that depends on references and a proposal for your project.")
        for r in results.values():
            lines.extend(self._status_note(r))
        lines.append("")
        lines.extend(f"Listing: {r.listing.url}" for r in recs)
        urls = [r.listing.url for r in recs] + [f.evidence_url for rr in results.values() if rr for f in rr.facts]
        reply = self._finish(s, "compare_deep", "", "\n".join(dict.fromkeys(lines)), extra_urls=tuple(urls))
        reply.table = table
        reply.quick_replies = ("How do they compare on budget?", "Which has more nonprofit experience?",
                               "Draft an introductory email")
        return reply

    def _compat(self, s: Session, fu: FollowUp, lst: Listing, text: str):
        rec = self._rec_for(s, lst.id)
        res = self._research_for(s, lst, "research_company")
        self._remember(s, [lst.id], focus=lst.id)
        if rec is None:
            return self._plain(s, "clarify_company", "I couldn't assess that company.")
        facts = res.facts if res else []
        if res is not None and not res.simulated:
            rec = compat.enrich(rec, facts)
        c = compat.assess(rec, s.needs, facts, timeline=s.timeline, config=self.compat_config)
        lines = [compat.render_assessment(c)]
        lines.extend(self._status_note(res))
        lines.append("")
        lines.append("Source links: " + " | ".join(u for _, u, _ in self._sources(res, lst)[:4]))
        r = self._reply(s, "compat", lines, lst, res, quick=("Who should I contact?",
                        "Compare it with another company", "What questions should I ask them?"))
        badge = getattr(self, "badges", {}).get(lst.id)
        r.compat = c.payload(badge.label if badge else "")
        return r

    def external_block(self, s: Session) -> list[str]:
        """Lines describing providers found OUTSIDE the directory (clearly labelled), or notes."""
        from ..research.budget import ResearchBlocked
        from ..research.service import discover_external
        svc = getattr(self, "research", None)
        enabled, search_on = self.research_flags()
        if svc is None or not (enabled and search_on):
            return ["Searching beyond the AltruList directory isn't switched on, so I only know about listed "
                    "providers."]
        cat = s.needs.intent_label or (s.needs.services[0] if s.needs.services else "")
        if not cat:
            return ["Tell me what kind of provider you need first, and I can look beyond the directory."]
        region = next((p.title() for p in s.needs.locations), "")
        try:
            leads = discover_external(svc, cat, region, s.research_id or "anon", self.index.snapshot.listings,
                                      self.external_leads, self.today or date.today())
        except ResearchBlocked as e:
            return [str(e)]
        except OSError:
            return ["The web search service is unavailable right now."]
        if not leads:
            return ["I didn't find clearly relevant providers outside the directory."]
        lines = ["Providers found on the open web that are NOT AltruList members (AltruList has not "
                 "vetted them, and nothing about them is verified):"]
        for x in leads[:4]:
            lines.append(f"  - {x.name}: {x.source_url}" + (" [TEST FIXTURE]" if x.simulated else ""))
        lines.append("I've noted that people are looking for this so AltruList can consider recruiting providers.")
        self._external_urls = tuple(x.source_url for x in leads)
        return lines

    def _external(self, s: Session):
        self._external_urls: tuple[str, ...] = ()
        lines = self.external_block(s)
        return self._finish(s, "external", "", "\n".join(lines), extra_urls=self._external_urls)

    def _advice(self, s: Session, text: str):
        g = match_guidance(text)
        if g:
            topic, body = g
            return self._reply(s, "advice", [f"On {topic}: {body}", "", GENERAL_NOTE,
                                             "Want help finding or contacting a provider?"], None, None)
        return self._reply(s, "advice", ["I can give general guidance on: " + ", ".join(guidance_topics())
                                         + ". Ask about one of those, or tell me what you need help finding."],
                           None, None)
