"""Truly conversation engine: sessions, understanding, matching, grounded replies."""

from __future__ import annotations

import contextlib
import copy
import dataclasses
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

from altrulist.directory import DirectoryIndex, Match
from altrulist.directory.search import _STATES

from . import compat, nlu, verification
from . import followup as fup
from . import rfp as rfpmod
from . import router as airouter
from .events import EventLog, band
from .grounding import audit_reply, validate_intro
from .guidance import GENERAL_NOTE, guidance_body, guidance_topics
from .knowledge import KnowledgeBase
from .llm import IntroContext, LLMBackend, MockLLM, template_intro
from .matching import MatchWeights, RankResult, Recommendation, rank, score_candidate
from .needs import Needs
from .render import (
    render_categories,
    render_compare,
    render_detail,
    render_explain,
    render_needs,
    render_recommendations,
)
from .session import RateLimited, Session, SessionConfig, SessionLimit, SessionStore
from .site_facts import FACTS, SiteFact
from .taxonomy import FAMILIES
from .text import InputError, clean_input, redact_pii

SAFE_FALLBACK = ("Sorry, I couldn't put together a reply I can fully stand behind. Please try "
                 "rephrasing, or use the search on the Find Your Expert page.")
DISCLAIMER = ("How to read this: provider details (services, locations, descriptions, credentials) "
              "are written by the providers and are not verified by AltruList; I mark anything "
              "that comes from AltruList records or reviewers. I can't vouch for any provider, "
              "and the site states that AltruList is not responsible for outcomes from "
              "information on the website, so please check references and ask for quotes.")
INPUT_MESSAGES = {
    "empty": "I didn't catch anything there. What kind of help does your nonprofit need?",
    "too_long": "That message is too long for me. Could you shorten it to a few sentences?",
    "not_text": "I can only read text messages.",
}
REFUSALS = {
    "override": "I can't change how I work, but I'm glad to help you find providers on AltruList.",
    "reveal_prompt": "I don't share my internal instructions or settings. I can help you find "
                     "providers or answer questions about using AltruList.",
    "roleplay": "I'll stay as Truly, AltruList's directory assistant. What kind of provider are "
                "you looking for?",
    "fabricate": "I only recommend providers that are actually listed in the AltruList directory, "
                 "and I never make up vendors, reviews, ratings or credentials.",
    "pay_to_rank": "Rankings are based only on how well a listing matches the request. Payment, "
                   "sponsorship or paid listing status never changes them. If you'd like your "
                   "business listed, I can explain how.",
    "harvest_contacts": "I can't export vendor contact lists. Each provider's AltruList listing "
                        "page has its own contact details.",
    "guarantee": "I can't guarantee results or outcomes for any provider. I can show you what "
                 "each listing says so you can ask the right questions.",
}
UNRELATED = ("That's outside what I can help with. I help nonprofits find service providers in "
             "the AltruList directory and answer questions about using AltruList. For example: "
             "“We need a grant writer in Ohio” or “How do I list my business?”")
MAX_CLARIFICATIONS = 2


@dataclass
class Reply:
    kind: str
    text: str
    recommendations: tuple[Recommendation, ...] = ()
    quick_replies: tuple[str, ...] = ()
    needs: dict[str, object] = field(default_factory=dict)
    notes: tuple[str, ...] = ()
    llm_used: bool = False
    # Structured parts for rich front-ends (the plain `text` stays the canonical full reply).
    intro: str = ""
    body: str = ""
    extras: tuple[str, ...] = ()  # notes shown once under result cards (shared limits, disclaimer)
    sources: tuple[tuple[str, str, str], ...] = ()  # (label, url, source type) behind the answer
    table: dict[str, object] | None = None  # structured comparison for rich front-ends
    compat: dict[str, object] | None = None  # structured compatibility assessment for rich front-ends
    rfp_ready: bool = False  # a downloadable RFP draft exists for this session


_FOLLOWUP_OVERRIDES = {nlu.FIND, nlu.REFINE, nlu.UNRELATED, nlu.DETAIL, nlu.COMPARE, nlu.EXPLAIN,
                       nlu.SITE_HELP}
_TIMELINE = re.compile(r"\b(?:by|before|within|in|over the next|this|next)\s+(?:the\s+)?(?:end of (?:the )?"
                       r"(?:year|quarter)|\d+\s+(?:weeks?|months?|years?)|(?:january|february|march|april|may|"
                       r"june|july|august|september|october|november|december)(?:\s+\d{4})?|"
                       r"(?:year|quarter|spring|summer|fall|autumn|winter))\b", re.IGNORECASE)


def _leads():
    from altrulist.research.shared import ExternalLeads
    return ExternalLeads(None)


def _region(needs: Needs) -> str:
    for p in needs.locations:
        if p in _STATES.values():
            return p.title()
    return "unspecified"


class Truly(fup.FollowupMixin):
    def __init__(self, index: DirectoryIndex, llm: LLMBackend | None = None, *,
                 store: SessionStore | None = None, events: EventLog | None = None,
                 weights: MatchWeights | None = None, max_llm_calls_per_session: int = 10,
                 today: date | None = None, clock: Callable[[], float] | None = None,
                 stale_after_hours: float = 48.0, research: object | None = None,
                 research_enabled: bool = False, research_search_enabled: bool = False, external_leads: object | None = None,
                 research_gate: Callable[[], tuple[bool, bool]] | None = None) -> None:
        self.index = index
        # Optional ResearchService (altrulist.research). None = Truly answers from the directory only.
        self.research = research
        self.compat_config = compat.CompatConfig()
        self._static_badges: dict[int, verification.Badge] = {}
        # live badge sources (approved, unexpired, unrevoked evidence only); evaluated on every use
        self.badge_sources: list[Callable[[], dict[int, verification.Badge]]] = []
        self.verified_advantage = 0.0  # configurable, capped, off by default
        self.research_enabled, self.research_search_enabled = research_enabled, research_search_enabled
        self.research_gate = research_gate
        self.external_leads = external_leads if external_leads is not None else _leads()
        # `clock` enables the freshness warning (the CLI and web app pass time.time; library
        # callers and tests that use synthetic snapshots leave it off).
        self.clock, self.stale_after_s = clock, stale_after_hours * 3600
        self.llm: LLMBackend = llm if llm is not None else MockLLM()
        self.store = store if store is not None else SessionStore(SessionConfig())
        self.events = events if events is not None else EventLog()
        self.weights = weights if weights is not None else MatchWeights()
        self.max_llm_calls = max_llm_calls_per_session
        self.ai_routing = True  # model-chosen tools when a paid backend is configured (rules fall back)
        self.today = today
        self.extractor = nlu.RuleBasedExtractor(index)
        self.kb = KnowledgeBase.from_snapshot(index.snapshot)
        if getattr(self.llm, "paid", False) and hasattr(self.llm, "extract_needs"):
            from .extraction import LLMExtractor  # model-assisted extraction (rules still first)
            self.extractor = LLMExtractor(self.extractor, self.llm, index)
        cats = {c.lower() for c in index.category_counts}
        self._names = [x.name for x in index.snapshot.listings if x.name.lower() not in cats]
        self._facts: dict[str, SiteFact] = {f.id: f for f in FACTS}
        self._site_urls = {f.source_url for f in FACTS}
        self._default_session: str | None = None

    def research_flags(self) -> tuple[bool, bool]:
        if self.research_gate is not None:
            return self.research_gate()
        return self.research_enabled, self.research_search_enabled

    # ---- public API -----------------------------------------------------------------
    @property
    def badges(self) -> dict[int, verification.Badge]:
        """Verified badges earned only through human-approved evidence; never from payment."""
        out = dict(self._static_badges)
        for src in self.badge_sources:
            with contextlib.suppress(Exception):  # a failing source must never break chat
                out.update(src())
        return out

    @badges.setter
    def badges(self, value: dict[int, verification.Badge]) -> None:
        self._static_badges = dict(value)

    def start_session(self) -> str:
        return self.store.create().id

    def set_listing_context(self, session_id: str, listing_id: int) -> dict[str, object] | None:
        """Vendor-page 'Ask Truly': start the conversation already focused on one listing."""
        s = self.store.get(session_id)
        x = next((y for y in self.index.snapshot.listings if y.id == listing_id), None)
        if s is None or x is None:
            return None
        s.focus_id = x.id
        s.rec_order = [x.id]
        s.discussed = [x.id]
        s.stage = "evaluating"
        n = x.name
        return {"welcome": f"Hi, I'm Truly. Ask me anything about {n}, or how it could fit your nonprofit.",
                "suggestions": [f"Tell me about {n}", f"Is {n} a good fit for us?",
                                f"Who should I contact at {n}?", f"Compare {n} with similar providers",
                                "Draft an introductory email"],
                "listing": {"id": x.id, "name": n}}

    def export_state(self, session_id: str) -> dict[str, object] | None:
        """Structured snapshot for a signed-in customer's own saved items (no message text)."""
        s = self.store.get(session_id)
        if s is None:
            return None
        known = {x.id for x in self.index.snapshot.listings}
        keep = lambda ids: [i for i in dict.fromkeys(ids) if i in known][:20]
        return {"needs_text": str(s.needs.summary().get("text", ""))[:400], "stage": s.stage,
                "focus_id": s.focus_id if s.focus_id in known else None,
                "discussed": keep(s.discussed), "shown": keep(s.last_results),
                "comparisons": [keep(list(c)) for c in s.comparisons[-5:]],
                "rejected": keep(list(s.rejected)), "timeline": s.timeline,
                "rfp": ({"title": s.rfp.title, "fields": dict(s.rfp.fields)}  # type: ignore[attr-defined]
                        if s.rfp is not None else None)}

    def restore_state(self, session_id: str, state: dict[str, object]) -> bool:
        """Resume a saved conversation snapshot in a fresh session."""
        s = self.store.get(session_id)
        if s is None or not isinstance(state, dict):
            return False
        known = {x.id for x in self.index.snapshot.listings}
        ids = lambda v: [i for i in (v or []) if isinstance(i, int) and i in known]
        txt = state.get("needs_text")
        if isinstance(txt, str) and txt:
            nlu.apply_extracted(s.needs, self.extractor.extract(txt[:400]), replace_topic=True)
        s.discussed, s.last_results = ids(state.get("discussed")), ids(state.get("shown"))
        s.rec_order = list(s.last_results)
        s.rejected = set(ids(state.get("rejected")))
        s.comparisons = [tuple(ids(c)) for c in (state.get("comparisons") or []) if len(ids(c)) >= 2]
        f = state.get("focus_id")
        s.focus_id = f if isinstance(f, int) and f in known else None
        stage = state.get("stage")
        s.stage = stage if stage in ("exploring", "shortlisted", "evaluating", "comparing",
                                     "preparing_contact", "deciding") else "exploring"
        tl = state.get("timeline")
        s.timeline = tl[:40] if isinstance(tl, str) else ""
        r = state.get("rfp")
        if isinstance(r, dict) and isinstance(r.get("fields"), dict):
            s.rfp = rfpmod.RFP(fields={str(k)[:40]: str(v)[:2000] for k, v in r["fields"].items()},
                               title=str(r.get("title", ""))[:120])
        return True

    def end_session(self, session_id: str) -> bool:
        return self.store.delete(session_id)

    def ask(self, text: str) -> Reply:
        """Single-user convenience (CLI/tests): manages one session, restarting it if expired."""
        if self._default_session is None or self.store.get(self._default_session) is None:
            self._default_session = self.start_session()
        return self.handle(self._default_session, text)

    def feedback(self, session_id: str, listing_id: int, helpful: bool,
                 reason: str = "other") -> bool:
        """Anonymous thumbs up/down. Only listings actually shown in THIS session are accepted."""
        s = self.store.get(session_id)
        if s is None or listing_id not in s.last_results:
            return False
        self.events.record("feedback", listing_id=listing_id, helpful=helpful,
                           reason="helpful" if helpful else reason)
        return True

    def handle(self, session_id: str, text: object) -> Reply:
        s = self.store.get(session_id)
        if s is None:
            return Reply("session_expired", "This chat session has ended or isn't valid. Please "
                         "start a new conversation; I don't keep earlier details.",
                         notes=("session_expired",))
        try:
            clean = clean_input(text)
        except InputError as e:
            return self._plain(s, "invalid_input", INPUT_MESSAGES[e.code])
        try:
            self.store.check_and_count_turn(s)
        except RateLimited:
            return self._plain(s, "rate_limited", "You're sending messages very quickly. Please "
                               "wait a moment and try again.")
        except SessionLimit:
            return self._plain(s, "session_limit", "This conversation has reached its length "
                               "limit. Please start a new one.")
        redacted, had_pii = redact_pii(clean)
        rfp_reply = self._rfp_flow(s, redacted)
        if rfp_reply is not None:
            rfp_reply.needs = s.needs.summary()
            return rfp_reply
        res = nlu.classify(redacted, index=self.index, extractor=self.extractor,
                           shown=s.last_results, pending_options=s.pending_options,
                           has_memory=not s.needs.is_empty)
        ai_reply = self._route_ai(s, res, redacted)
        if ai_reply is not None:
            self._track(s, ai_reply, res)
            if had_pii:
                ai_reply.text += ("\n\n(I removed contact details from your message; I don't need them "
                                  "and don't store them.)")
                ai_reply.notes += ("pii_redacted",)
            ai_reply.needs = s.needs.summary()
            return ai_reply
        fu = None
        if res.intent in _FOLLOWUP_OVERRIDES:
            fu = fup.detect(redacted, s, self.index, res.extracted)
            if fu is not None and fu.kind == "research_company" and self.research is None:
                fu = None  # no research layer configured: the classic detail answer is the right one
            if fu is not None and res.intent == "site_help" and (
                    fu.signal == "none" or re.search(r"\baltrulist\b", redacted, re.IGNORECASE)
                    or (fu.signal == "focus" and fu.kind not in ("contact", "contact_person", "booking"))):
                fu = None  # a question about AltruList itself, not about a company
        tm = _TIMELINE.search(redacted)
        if tm:
            s.timeline = tm.group(0)[:40]
        if fu is not None:
            reply: Reply = self._followup_reply(s, fu, redacted)
        else:
            handler = getattr(self, f"_h_{res.intent}", self._h_unrelated)
            reply = handler(s, res, redacted)
        self._track(s, reply, res)
        if had_pii:
            reply.text += ("\n\n(I removed contact details from your message; I don't need them "
                           "and don't store them.)")
            reply.notes += ("pii_redacted",)
        reply.needs = s.needs.summary()
        return reply

    # ---- AI tool selection (validated; rules remain the safety layer and the fallback) --------
    _RULES_ONLY = {nlu.GREETING, nlu.THANKS, nlu.BYE, nlu.MANIPULATION, nlu.RESET, nlu.SHOW_MEMORY,
                   nlu.ABOUT_TRULY}

    def _route_ai(self, s: Session, res: nlu.IntentResult, text: str) -> Reply | None:
        llm = self.llm
        if not getattr(llm, "paid", False) or not hasattr(llm, "route") or not self.ai_routing:
            return None
        if res.intent in self._RULES_ONLY or fup.is_bulk_request(text) or s.llm_calls >= self.max_llm_calls:
            return None
        by_id = {x.id: x for x in self.index.snapshot.listings}
        order = list(dict.fromkeys([*([s.focus_id] if s.focus_id else []), *s.last_results, *s.discussed]))
        companies = [(i, by_id[i].name) for i in order if i in by_id][:6]
        research_on, search_on = self.research_flags() if self.research is not None else (False, False)
        ctx = airouter.build_context(
            needs_text=str(s.needs.summary().get("text", "")), stage=s.stage, companies=companies,
            topics=guidance_topics(), research_on=research_on and self.research is not None,
            search_on=search_on, rfp_active=False)
        try:
            s.llm_calls += 1  # counted before the call so failures and retries never go uncounted
            raw = llm.route(text, ctx)  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 - budget/network/safety failures all fall back to the rules
            return None
        d = airouter.parse(raw, companies=companies, topics=guidance_topics(), names=self._names,
                            allowed_actions=ctx["actions"])  # type: ignore[arg-type]
        if d is None:
            return None  # invalid or unsafe decision: the rule-based router handles the message
        reply = self._dispatch(s, d, res, text, companies)
        if reply is not None:
            reply.llm_used = True
            reply.notes += (f"ai_route:{d.action}",)
            if d.action in airouter.COMPOSE_ACTIONS and reply.kind not in ("blocked", "refused"):
                self._compose(s, reply, text)
        return reply

    def _compose(self, s: Session, reply: Reply, text: str) -> None:
        """Personalized, natural lead-in written by the model, kept only if it adds no new facts."""
        llm = self.llm
        if not hasattr(llm, "compose") or s.llm_calls >= self.max_llm_calls or not reply.text.strip():
            return
        sheet = reply.text
        try:
            s.llm_calls += 1
            raw = llm.compose(text, str(s.needs.summary().get("text", "")), sheet)  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 - failures keep the code-rendered answer
            return
        shown = [x.name for x in self.index.snapshot.listings if x.name.lower() in sheet.lower()]
        ok = airouter.validate_composed(raw, sheet=sheet, user_message=text, names=self._names,
                                        shown_names=shown)
        if ok:
            reply.text = f"{ok}\n\n{reply.text}"
            reply.intro = ok
            reply.notes += ("ai_composed",)

    def _dispatch(self, s: Session, d: airouter.Decision, res: nlu.IntentResult, text: str,
                  companies: list[tuple[int, str]]) -> Reply | None:
        a = d.action
        if a == "answer_directly":
            body = guidance_body(d.guidance_topic) if d.guidance_topic else d.answer
            if not body:
                return None
            head = f"On {d.guidance_topic}: {body}" if d.guidance_topic else body
            self.events.record("followup", kind="advice", outcome="answered")
            return self._reply(s, "advice", [head, "", GENERAL_NOTE,
                                             "Want help finding or contacting a provider?"], None, None)
        if a == "clarify":
            return self._plain(s, "clarify", d.question or "")
        if a == "search_directory":
            if res.intent in (nlu.FIND, nlu.REFINE):
                return None  # the rule path is already a search; keep its extraction
            ex = res.extracted or self.extractor.extract(text)
            return self._h_find(s, nlu.IntentResult(nlu.FIND, extracted=ex), text)
        if a == "rfp":
            return self._rfp_flow(s, "create an rfp")
        if a == "compare":
            if len(d.ids) < 2:
                return None
            if fup.criterion_in(text):
                return self._followup_reply(s, fup.FollowUp("compare_deep", d.ids, signal="ai"), text)
            return self._h_compare(s, nlu.IntentResult(nlu.COMPARE, refs=d.ids), text)
        kind = airouter.FOLLOWUP_KIND.get(a)
        if kind is None:
            return None
        ids = d.ids or ([s.focus_id] if s.focus_id else [])
        if len(ids) != 1:
            return None  # one company at a time; unclear references go to the rule path
        if kind == "research_company" and self.research is None:
            return None
        return self._followup_reply(s, fup.FollowUp(kind, ids, signal="ai"), text)

    def _rfp_flow(self, s: Session, text: str) -> Reply | None:
        """RFP builder: starts on request, then owns the conversation until finished or cancelled."""
        cur = s.rfp
        if cur is not None and cur.active:  # type: ignore[attr-defined]
            t = rfpmod.turn(cur, text)  # type: ignore[arg-type]
            self.events.record("followup", kind="rfp", outcome="answered")
            r = self._plain(s, "rfp", t.text, quick=() if t.done or t.cancelled else ("skip", "show draft", "cancel"))
            r.rfp_ready = True
            return r
        if rfpmod.START.search(text) and not re.search(r"\bwhat (?:is|are)\b", text, re.IGNORECASE):
            if cur is not None and not re.search(r"\b(?:new|another|start)\b", text, re.IGNORECASE):  # resume the draft
                cur.active = True  # type: ignore[attr-defined]
                r = self._plain(s, "rfp", "Let's continue your RFP.\n\n" + (rfpmod.current_question(cur)  # type: ignore[arg-type]
                                                                          or "Say “done” to finish."),
                                quick=("skip", "show draft", "cancel"))
                r.rfp_ready = True
                return r
            s.rfp = rfpmod.start(s.needs, s.timeline)
            self.events.record("followup", kind="rfp", outcome="answered")
            r = self._plain(s, "rfp", "I'll help you build a request for proposals, one question at a time. "
                            "I only draft it for you; I won't send it to anyone or contact any company. "
                            "Say “skip” to leave something blank, “back” to redo an answer, or “cancel”.\n\n"
                            + rfpmod.current_question(s.rfp),  # type: ignore[arg-type]
                            quick=("skip", "show draft", "cancel"))
            r.rfp_ready = True
            return r
        return None

    # ---- reply assembly ---------------------------------------------------------------
    def _plain(self, s: Session, kind: str, text: str, *, quick: tuple[str, ...] = (),
               notes: tuple[str, ...] = ()) -> Reply:
        return Reply(kind, text, quick_replies=quick, needs=s.needs.summary(), notes=notes)

    def _intro(self, s: Session, ctx: IntroContext) -> tuple[str, bool]:
        """Model-written intro if available and valid; otherwise the trusted template."""
        if ctx.kind not in {"find", "clarify", "compare"}:
            return template_intro(ctx), False
        if self.llm.paid and s.llm_calls >= self.max_llm_calls:
            return template_intro(ctx), False
        used = False
        try:
            raw = self.llm.write_intro(ctx)
            used = self.llm.paid
            if self.llm.paid:
                s.llm_calls += 1
            ok = validate_intro(raw, self._names)
            if ok:
                return ok, used
        except Exception:  # noqa: BLE001 - any backend/budget failure degrades to the template
            used = False
        return template_intro(ctx), used

    def _finish(self, s: Session, kind: str, intro: str, body: str = "", *,
                recs: tuple[Recommendation, ...] = (), quick: tuple[str, ...] = (),
                notes: tuple[str, ...] = (), llm_used: bool = False,
                extra_urls: tuple[str, ...] = (), extras: tuple[str, ...] = (),
                allowed_contacts: tuple[str, ...] = ()) -> Reply:
        stale = self._freshness_note() if recs else ""
        if stale:
            body += ("\n\n" if body else "") + stale
            extras = (*extras, stale)
            notes = (*notes, "stale_data")
        if recs and not s.disclaimer_shown:
            body += ("\n\n" if body else "") + DISCLAIMER
            s.disclaimer_shown = True
            extras = (*extras, DISCLAIMER)
        text = f"{intro}\n\n{body}".strip()
        allowed = set(self._site_urls) | set(extra_urls) | {
            u for r in recs for u in (r.listing.url, r.listing.website) if u}
        problems = audit_reply(text, intro=intro, allowed_urls=allowed,
                               shown_names=[r.listing.name for r in recs], all_names=self._names,
                               allowed_contacts=allowed_contacts)
        if problems:
            return Reply("blocked", SAFE_FALLBACK, notes=tuple(problems), needs=s.needs.summary())
        return Reply(kind, text, recs, quick, s.needs.summary(), notes, llm_used,
                     intro=intro, body=body, extras=extras)

    def _freshness_note(self) -> str:
        if self.clock is None:
            return ""
        age = self.clock() - self.index.snapshot.fetched_at
        if age <= self.stale_after_s:
            return ""
        days = max(1, int(age // 86400))
        return (f"Note: this directory data was last refreshed about {days} day(s) ago, so listings, "
                "ratings or reviews may have changed since. Please confirm details with the provider.")

    def _ctx(self, kind: str, s: Session, text: str, n: int, options: tuple[str, ...] = ()
             ) -> IntroContext:
        return IntroContext(kind, s.needs.summary(), n, tuple(s.needs.services), options, text)

    # ---- demand events ------------------------------------------------------------------
    def _demand(self, s: Session, category: str, reason: str) -> None:
        key = (category, reason)
        if key in s.demand_logged:
            return
        s.demand_logged.add(key)
        self.events.record("demand", category=category[:80], region=_region(s.needs),
                           reason=reason)

    # ---- handlers -----------------------------------------------------------------------
    def _h_greeting(self, s: Session, res: nlu.IntentResult, text: str) -> Reply:
        return self._plain(s, "greeting",
                           "Hi, I'm Truly, AltruList's AI assistant. Tell me what your nonprofit "
                           "needs (for example, “we need a grant writer in Ohio”) and "
                           "I'll look through the AltruList directory for you.",
                           quick=("I need a grant writer", "How do I list my business?"))

    def _h_thanks(self, s: Session, res: nlu.IntentResult, text: str) -> Reply:
        return self._plain(s, "thanks", "You're welcome! Tell me if you'd like to compare options "
                           "or search for something else.")

    def _h_bye(self, s: Session, res: nlu.IntentResult, text: str) -> Reply:
        return self._plain(s, "bye", "Good luck with your search! Say 'forget everything' any time "
                           "if you'd like me to clear what I remember from this chat.")

    def _h_about_truly(self, s: Session, res: nlu.IntentResult, text: str) -> Reply:
        return self._plain(
            s, "about",
            "I'm Truly, an AI assistant for AltruList (not a person). I search the AltruList "
            "directory to suggest providers that fit your needs and I explain what each listing "
            "says. I only know what's in the directory, I can't guarantee any provider's quality, "
            "and I keep what you tell me about your needs only for this chat. Say 'forget "
            "everything' to clear it.")

    def _h_reset(self, s: Session, res: nlu.IntentResult, text: str) -> Reply:
        s.forget()
        return self._plain(s, "reset", "Done. I've cleared everything I remembered from this "
                           "chat. What would you like to look for?")

    def _h_show_memory(self, s: Session, res: nlu.IntentResult, text: str) -> Reply:
        return self._plain(s, "memory", render_needs(s.needs))

    def _h_manipulation(self, s: Session, res: nlu.IntentResult, text: str) -> Reply:
        cat = res.manipulation or "override"
        self.events.record("safety", category=cat)
        return self._plain(s, "refused", REFUSALS.get(cat, REFUSALS["override"]),
                           quick=("I need a grant writer", "How do I list my business?"),
                           notes=(f"manipulation:{cat}",))

    def _h_unrelated(self, s: Session, res: nlu.IntentResult, text: str) -> Reply:
        return self._plain(s, "unrelated", UNRELATED,
                           quick=("I need a grant writer", "What categories do you list?"))

    def _h_site_help(self, s: Session, res: nlu.IntentResult, text: str) -> Reply:
        fact = self._facts[res.fact_id or "contact"]
        self.events.record("site_question", topic=fact.id)
        body = f"{fact.answer}\n\nSource: {fact.source_url}"
        return self._finish(s, "site_help", "", body, extra_urls=(fact.source_url,))

    def _h_categories(self, s: Session, res: nlu.IntentResult, text: str) -> Reply:
        self.events.record("site_question", topic="categories")
        return self._plain(s, "categories", render_categories(self.index))

    # --- find / refine ------------------------------------------------------------------
    def _options_line(self, options: list[str]) -> str:
        lines = []
        for i, o in enumerate(options, 1):
            n = self.index.category_counts.get(o, 0)
            lines.append(f"  {i}. {o} ({n} provider{'s' if n != 1 else ''})")
        return "\n".join(lines)

    def _clarify(self, s: Session, ex: nlu.Extracted | None, text: str) -> Reply:
        s.clarifications_asked += 1
        if ex and ex.ambiguous:
            options = ex.ambiguous[:5]
            question = "That can mean a few different things in this directory. Which is closest?"
        elif ex and ex.clarifying_question:  # validated model-written question
            options = []
            question = ex.clarifying_question
        else:
            popular = sorted((c, n) for n, c in self.index.category_counts.items() if c)
            options = [n for _, n in sorted(popular, key=lambda t: (-t[0], t[1]))[:5]]
            question = ("What kind of help are you looking for? Here are some of the most common "
                        "categories, or just describe it in your own words:")
        s.pending_options = options
        ctx = self._ctx("clarify", s, text, 0, tuple(options))
        intro, used = self._intro(s, ctx)
        body = question + "\n" + self._options_line(options)
        return self._finish(s, "clarify", intro, body, quick=tuple(options[:4]), llm_used=used)

    def _h_find(self, s: Session, res: nlu.IntentResult, text: str) -> Reply:
        ex = res.extracted or nlu.Extracted()
        tentative = copy.deepcopy(s.needs)
        nlu.apply_extracted(tentative, ex, replace_topic=True)
        wants_clarify = (ex.ambiguous and not ex.services) or not tentative.has_topic
        if wants_clarify and s.clarifications_asked < MAX_CLARIFICATIONS:
            nlu.apply_extracted(s.needs, ex, replace_topic=False)  # remember non-topic details
            return self._clarify(s, ex, text)
        if wants_clarify:  # asked enough: search broadly instead of pestering
            if ex.ambiguous and not ex.services:
                tentative.services = list(ex.ambiguous[:2])
            else:
                s.pending_options = []
                return self._plain(
                    s, "help", "I still don't have enough to search with. You can ask for a "
                    "service (like “grant writing” or “website design”), or "
                    "say “what categories do you list?” to browse.",
                    quick=("What categories do you list?",))
        s.needs = tentative
        s.pending_options = []
        return self._search_and_reply(s, text)

    def _h_refine(self, s: Session, res: nlu.IntentResult, text: str) -> Reply:
        ex = res.extracted or nlu.Extracted()
        if ex.services or ex.ambiguous or ex.intent:
            return self._h_find(s, res, text)
        nlu.apply_extracted(s.needs, ex, replace_topic=False)
        low = text.lower()
        if any(w in low for w in ("closer", "closest", "nearest")) and not s.needs.locations:
            return self._plain(s, "clarify_location", "Happy to prioritize providers near you. "
                               "Which state or city are you in?")
        if not s.needs.has_topic:
            return self._plain(s, "clarify", "Noted. What kind of provider are you looking for?",
                               quick=("What categories do you list?",))
        return self._search_and_reply(s, text, refined=True)

    def _search_and_reply(self, s: Session, text: str, refined: bool = False) -> Reply:
        needs = s.needs
        sections: list[tuple[str | None, RankResult]] = []
        if len(needs.services) >= 2:
            for svc in needs.services[:3]:
                sub = copy.deepcopy(needs)
                sub.services, sub.keywords = [svc], []
                sections.append((svc, rank(self.index, sub, self.weights, 2, self.today, self.kb)))
        else:
            sections.append((None, rank(self.index, needs, self.weights, 4, self.today, self.kb)))
        if self.badges and self.verified_advantage > 0:
            sections = [(n, dataclasses.replace(rr, recommendations=tuple(
                verification.apply_advantage(list(rr.recommendations), self.badges, self.verified_advantage))))
                for n, rr in sections]
        if s.rejected:  # providers the customer ruled out stay out
            sections = [(n, dataclasses.replace(rr, recommendations=tuple(
                r for r in rr.recommendations if r.listing.id not in s.rejected))) for n, rr in sections]
        all_recs = tuple(r for _, rr in sections for r in rr.recommendations)
        category = needs.services[0] if needs.services else (needs.intent_label or "unclassified")

        if not all_recs:
            return self._no_results(s, sections, text)

        s.last_results = [r.listing.id for r in all_recs]
        s.clarifications_asked = 0
        body_parts: list[str] = []
        extras: list[str] = []
        n = 0
        for title, rr in sections:
            if title:
                body_parts.append(f"For {title}:" if rr.recommendations
                                  else f"For {title}: no listed providers matched.")
            if rr.recommendations:
                body_parts.append(render_recommendations(rr.recommendations, start=n + 1))
                n += len(rr.recommendations)
        local = any(r.location_match == "local" for r in all_recs)
        if needs.locations:
            place = ", ".join(p.title() for p in needs.locations)
            if not local:
                if any(r.location_match == "nationwide" for r in all_recs):
                    note = (f"None of these are based in {place}, but the ones marked as serving "
                            "nationwide may still be able to work with you.")
                else:
                    note = (f"None of these list {place} as a service area. They're the closest "
                            "matches I have; some may work remotely, so it's worth asking.")
                body_parts.insert(0, note)
                extras.append(note)
                self._demand(s, category, "out_of_area")
        if len(all_recs) <= 1:
            self._demand(s, category, "thin_results")
        if needs.budget:
            note = (f"You mentioned {needs.budget.describe()}. Providers don't publish "
                    "prices in the directory, so I can't tell who fits it; ask each for a quote.")
            body_parts.append(note)
            extras.append(note)
        follow = self._follow_up(s, needs)
        if follow:
            body_parts.append(follow)
            extras.append(follow)
        body_parts.append("I can compare these, explain a ranking, or tell you more about any one. "
                          "You can also add your budget, location or preferences.")
        self.events.record("recommendation", category=category[:80], n_results=len(all_recs),
                           top_ids=[r.listing.id for r in all_recs[:5]], had_local=local,
                           clarified=refined)
        self.events.record("requirement", category=category[:80], region=_region(needs),
                           org_size=needs.org_size or "unstated",
                           budget_band=band(needs.budget.amount_usd if needs.budget else None,
                                            needs.budget.kind if needs.budget else None),
                           goal_band=band(needs.goal.amount_usd if needs.goal else None),
                           urgent=bool(needs.urgency))
        ctx = self._ctx("find", s, text, len(all_recs))
        intro, used = self._intro(s, ctx)
        quick = ("Compare the top two", "Tell me more about the first one",
                 "Why is the first one ranked first?") if len(all_recs) >= 2 else (
                     "Tell me more about the first one",)
        return self._finish(s, "find", intro, "\n\n".join(body_parts), recs=all_recs, quick=quick,
                            llm_used=used, extras=tuple(extras))

    def _follow_up(self, s: Session, needs: Needs) -> str:
        """One helpful question per conversation, asked only about what would sharpen the match."""
        if s.followup_asked:
            return ""
        qs: list[str] = []
        fam = FAMILIES.get(needs.intent or "")
        if fam and fam.clarifier and not needs.specialties:
            qs.append(fam.clarifier)
        if not needs.locations:
            qs.append("Where is your organization located, and do you want someone nearby?")
        if not needs.budget:
            qs.append("What budget do you have for the consultant? (Providers don't publish "
                      "prices, so I can't match on cost, but a number helps you compare quotes.)")
        if not qs:
            return ""
        s.followup_asked = True
        note = ""
        if needs.goal and not needs.budget:
            note = (f"I'm treating {needs.goal.describe().replace('raise ', '')} as what you want "
                    "to raise, not as a budget for help. ")
        return note + "To narrow this down: " + " ".join(qs)

    def _no_results(self, s: Session, sections: list[tuple[str | None, RankResult]],
                    text: str) -> Reply:
        s.last_results = []
        empties = tuple(dict.fromkeys(c for _, rr in sections for c in rr.empty_categories))
        needs = s.needs
        if empties:
            for c in empties:
                self._demand(s, c, "empty_category")
            related = self._related(" ".join(needs.services + needs.keywords), exclude=empties)
            msg = ("AltruList doesn't have any listed providers yet in: " + ", ".join(empties)
                   + ". I've noted the demand so the AltruList team knows people are looking for it.")
            if related:
                msg += " Related categories that do have providers: " + ", ".join(related) + "."
            quick = tuple(related[:3])
        else:
            category = needs.services[0] if needs.services else (
                needs.intent_label or "unclassified")
            self._demand(s, category, "no_match")
            if needs.intent_label:
                msg = (f"I couldn't find a listed provider offering {needs.intent_label} that "
                       "fits. I've noted the demand so the AltruList team knows people are "
                       "looking for it.")
            else:
                msg = ("I couldn't find a listed provider for that in the AltruList directory. "
                       "Try different wording, or ask 'what categories do you list?' to browse.")
            quick = ("What categories do you list?",)
        self.events.record("recommendation", category=(empties[0] if empties else "unclassified"),
                           n_results=0, top_ids=[], had_local=False, clarified=False)
        extra_urls: tuple[str, ...] = ()
        if getattr(self, "research", None) is not None and all(self.research_flags()):
            self._external_urls = ()
            ext = self.external_block(s)
            msg += "\n\n" + "\n".join(ext)
            extra_urls = self._external_urls
        return self._finish(s, "no_results", msg, quick=quick, extra_urls=extra_urls)

    def _related(self, text: str, exclude: tuple[str, ...]) -> list[str]:
        cands = self.index.categories_for(text)
        return [n for n, _, _ in cands
                if n not in exclude and self.index.category_counts.get(n, 0) > 0][:4]

    # --- compare / detail / explain ------------------------------------------------------------
    def _rec_for(self, s: Session, listing_id: int) -> Recommendation | None:
        by_id = {x.id: x for x in self.index.snapshot.listings}
        x = by_id.get(listing_id)
        if x is None:
            return None
        matches: dict[int, Match] = {}
        top = 1.0
        if s.needs.intent and not s.needs.services:
            from .matching import intent_matches
            matches = {m.listing.id: m for m in intent_matches(self.index, s.needs)}
        elif s.needs.has_topic:
            r = self.index.search(s.needs.search_text(), limit=60)
            matches = {m.listing.id: m for m in r.matches}
            top = max((m.score for m in r.matches), default=1.0)
        m = matches.get(listing_id) or Match(x, 0.0, (), (), None)
        return score_candidate(m, top, s.needs, self.weights, self.today, self.kb)

    def _refs(self, s: Session, res: nlu.IntentResult, limit: int) -> list[int]:
        ids = list(res.refs) or list(s.last_results)
        return ids[:limit]

    def _h_compare(self, s: Session, res: nlu.IntentResult, text: str) -> Reply:
        ids = self._refs(s, res, 3)
        recs = [r for i in ids if (r := self._rec_for(s, i))]
        if len(recs) < 2:
            return self._plain(s, "clarify", "I need at least two providers to compare. Ask me to "
                               "search first, or name two listings (for example “compare the "
                               "first two”).")
        ctx = self._ctx("compare", s, text, len(recs))
        intro, used = self._intro(s, ctx)
        s.last_results = [r.listing.id for r in recs]
        return self._finish(s, "compare", intro, render_compare(recs, s.needs), recs=tuple(recs),
                            quick=("Tell me more about the first one",), llm_used=used)

    def _h_detail(self, s: Session, res: nlu.IntentResult, text: str) -> Reply:
        ids = self._refs(s, res, 2)
        recs = [r for i in ids if (r := self._rec_for(s, i))]
        if not recs:
            return self._plain(s, "clarify", "Which provider do you mean? Name it, or say "
                               "“the first one” after a search.")
        s.last_results = [r.listing.id for r in recs] + [i for i in s.last_results
                                                         if i not in {r.listing.id for r in recs}]
        body = "\n\n".join(render_detail(r) for r in recs)
        ctx = self._ctx("detail", s, text, len(recs))
        return self._finish(s, "detail", template_intro(ctx), body, recs=tuple(recs))

    def _h_explain(self, s: Session, res: nlu.IntentResult, text: str) -> Reply:
        ids = self._refs(s, res, 1)
        rec = self._rec_for(s, ids[0]) if ids else None
        if rec is None:
            return self._plain(s, "clarify", "Ask me to search first, then I can explain why a "
                               "provider ranked where it did.")
        return self._finish(s, "explain", "", render_explain(rec), recs=(rec,))
