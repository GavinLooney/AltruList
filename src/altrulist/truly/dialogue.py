"""Truly conversation engine: sessions, understanding, matching, grounded replies."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import date

from altrulist.directory import DirectoryIndex, Match
from altrulist.directory.search import _STATES

from . import nlu
from .events import EventLog
from .grounding import audit_reply, validate_intro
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


def _region(needs: Needs) -> str:
    for p in needs.locations:
        if p in _STATES.values():
            return p.title()
    return "unspecified"


class Truly:
    def __init__(self, index: DirectoryIndex, llm: LLMBackend | None = None, *,
                 store: SessionStore | None = None, events: EventLog | None = None,
                 weights: MatchWeights | None = None, max_llm_calls_per_session: int = 10,
                 today: date | None = None) -> None:
        self.index = index
        self.llm: LLMBackend = llm if llm is not None else MockLLM()
        self.store = store if store is not None else SessionStore(SessionConfig())
        self.events = events if events is not None else EventLog()
        self.weights = weights if weights is not None else MatchWeights()
        self.max_llm_calls = max_llm_calls_per_session
        self.today = today
        self.extractor = nlu.RuleBasedExtractor(index)
        cats = {c.lower() for c in index.category_counts}
        self._names = [x.name for x in index.snapshot.listings if x.name.lower() not in cats]
        self._facts: dict[str, SiteFact] = {f.id: f for f in FACTS}
        self._site_urls = {f.source_url for f in FACTS}
        self._default_session: str | None = None

    # ---- public API -----------------------------------------------------------------
    def start_session(self) -> str:
        return self.store.create().id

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
        res = nlu.classify(redacted, index=self.index, extractor=self.extractor,
                           shown=s.last_results, pending_options=s.pending_options,
                           has_memory=not s.needs.is_empty)
        handler = getattr(self, f"_h_{res.intent}", self._h_unrelated)
        reply: Reply = handler(s, res, redacted)
        if had_pii:
            reply.text += ("\n\n(I removed contact details from your message; I don't need them "
                           "and don't store them.)")
            reply.notes += ("pii_redacted",)
        reply.needs = s.needs.summary()
        return reply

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
                extra_urls: tuple[str, ...] = ()) -> Reply:
        if recs and not s.disclaimer_shown:
            body += ("\n\n" if body else "") + DISCLAIMER
            s.disclaimer_shown = True
        text = f"{intro}\n\n{body}".strip()
        allowed = set(self._site_urls) | set(extra_urls) | {
            u for r in recs for u in (r.listing.url, r.listing.website) if u}
        problems = audit_reply(text, intro=intro, allowed_urls=allowed,
                               shown_names=[r.listing.name for r in recs], all_names=self._names)
        if problems:
            return Reply("blocked", SAFE_FALLBACK, notes=tuple(problems), needs=s.needs.summary())
        return Reply(kind, text, recs, quick, s.needs.summary(), notes, llm_used)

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
        if ex.services or ex.ambiguous:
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
                sections.append((svc, rank(self.index, sub, self.weights, 2, self.today)))
        else:
            sections.append((None, rank(self.index, needs, self.weights, 4, self.today)))
        all_recs = tuple(r for _, rr in sections for r in rr.recommendations)
        category = needs.services[0] if needs.services else "unclassified"

        if not all_recs:
            return self._no_results(s, sections, text)

        s.last_results = [r.listing.id for r in all_recs]
        s.clarifications_asked = 0
        body_parts: list[str] = []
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
                self._demand(s, category, "out_of_area")
        if len(all_recs) <= 1:
            self._demand(s, category, "thin_results")
        if needs.budget:
            body_parts.append(f"You mentioned {needs.budget.describe()}. Providers don't publish "
                              "prices in the directory, so I can't tell who fits it; ask each for "
                              "a quote.")
        body_parts.append("I can compare these, explain a ranking, or tell you more about any one. "
                          "You can also add your budget, location or preferences.")
        self.events.record("recommendation", category=category[:80], n_results=len(all_recs),
                           top_ids=[r.listing.id for r in all_recs[:5]], had_local=local,
                           clarified=refined)
        ctx = self._ctx("find", s, text, len(all_recs))
        intro, used = self._intro(s, ctx)
        quick = ("Compare the top two", "Tell me more about the first one",
                 "Why is the first one ranked first?") if len(all_recs) >= 2 else (
                     "Tell me more about the first one",)
        return self._finish(s, "find", intro, "\n\n".join(body_parts), recs=all_recs, quick=quick,
                            llm_used=used)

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
            category = needs.services[0] if needs.services else "unclassified"
            self._demand(s, category, "no_match")
            msg = ("I couldn't find a listed provider for that in the AltruList directory. Try "
                   "different wording, or ask 'what categories do you list?' to browse.")
            quick = ("What categories do you list?",)
        self.events.record("recommendation", category=(empties[0] if empties else "unclassified"),
                           n_results=0, top_ids=[], had_local=False, clarified=False)
        return self._finish(s, "no_results", msg, quick=quick)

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
        if s.needs.has_topic:
            r = self.index.search(s.needs.search_text(), limit=60)
            matches = {m.listing.id: m for m in r.matches}
            top = max((m.score for m in r.matches), default=1.0)
        m = matches.get(listing_id) or Match(x, 0.0, (), (), None)
        return score_candidate(m, top, s.needs, self.weights, self.today)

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
