"""Deterministic natural-language understanding: needs extraction, intents, references.

Rule-based on purpose: free, fast, testable and incapable of inventing vendors. An LLM-backed
extractor can later implement the same ``extract`` signature, constrained to this vocabulary.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from altrulist.directory import DirectoryIndex
from altrulist.directory.search import STOPWORDS, stem, tokenize

from .needs import Budget, Needs
from .site_facts import asks_for_categories, match_fact
from .text import detect_manipulation

# ---- intents ----------------------------------------------------------------------------
(GREETING, THANKS, BYE, ABOUT_TRULY, RESET, SHOW_MEMORY, SITE_HELP, CATEGORIES, COMPARE, DETAIL,
 EXPLAIN, FIND, REFINE, UNRELATED, MANIPULATION) = (
    "greeting", "thanks", "bye", "about_truly", "reset", "show_memory", "site_help",
    "categories", "compare", "detail", "explain", "find", "refine", "unrelated", "manipulation")

_ORD = {"first": 0, "1st": 0, "top": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2,
        "fourth": 3, "4th": 3, "fifth": 4, "5th": 4}
_ORD_WORDS = r"first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|top|last"

_HELP_VERBS = re.compile(
    r"\b(need|needs|looking for|look for|want|find|hire|recommend|suggest|help (me |us )?with|"
    r"who can|anyone|someone|do you have|are there|search for|seeking|in search of|require)\b", re.IGNORECASE)
_VAGUE = re.compile(r"^(please )?(help( me| us)?|can you help( me| us)?|(i|we) need (some )?help|"
                    r"(i'?m |we'?re |i am |we are )?looking for (something|someone|help)|"
                    r"i have a (question|problem)|i need (a )?(recommendation|suggestion)s?)\W*$",
                    re.IGNORECASE)
_OFFTOPIC = re.compile(r"\b(weather|forecast|poem|poetry|joke|recipe|song|lyrics|movie|sports?|"
                       r"score|stock|crypto|bitcoin|horoscope|translate|homework|calculate|"
                       r"president|election|news|capital of|essay|riddle|story about)\b|"
                       r"\d\s*[+*/=-]\s*\d", re.IGNORECASE)
_GREET = re.compile(r"^(hi|hello|hey|howdy|greetings|good (morning|afternoon|evening))\b[\s!.,]*"
                    r"(truly|there)?[\s!.,]*$", re.IGNORECASE)
_THANKS = re.compile(r"^(thanks|thank you|thx|much appreciated|appreciate it|great,? thanks)\b", re.IGNORECASE)
_BYE = re.compile(r"^(bye|goodbye|see you|that'?s all|no thanks|i'?m done|nothing else)\b", re.IGNORECASE)
_ABOUT = re.compile(r"\b(who are you|what are you|what can you do|how do you work|are you (a |an )?"
                    r"(bot|ai|human|real|robot|person)|what is truly|your name)\b", re.IGNORECASE)
_RESET = re.compile(r"\b(forget|delete|erase|clear|wipe|reset)\b.{0,30}\b(everything|my (data|"
                    r"info|information|details|session|conversation|chat|history)|this (chat|"
                    r"conversation)|all (of )?(it|that))\b|\b(start over|start fresh|new search|"
                    r"begin again|reset)\b", re.IGNORECASE)
_MEMORY = re.compile(r"\b(what (do|have) you (remember|know|saved|stored)|what did i (say|tell)|"
                     r"what have i told|what are you remembering|show (me )?my (info|data))\b", re.IGNORECASE)
_COMPARE = re.compile(r"\b(compare|comparison|versus|vs\.?|difference between|differences?|"
                      r"which (one )?is better|pros and cons|side by side|how do (they|these|those) "
                      r"(differ|compare)|better (choice|fit))\b", re.IGNORECASE)
_DETAIL = re.compile(r"\b(tell me more|more (info|information|details?)|learn more|more about|"
                     r"details? (on|about)|what (does|do) .{1,40} (do|offer|specialize)|"
                     r"who (is|are) |what is |about (the |that |this )?(" + _ORD_WORDS + r"|one)|"
                     r"website|link|contact (info|details)|how (do|can) i (contact|reach))\b", re.IGNORECASE)
_EXPLAIN = re.compile(r"\b(why (did you|is|are|was)|how did you (pick|choose|rank|decide)|"
                      r"explain (the |your )?(ranking|match|recommendation|score)|"
                      r"what makes .{1,30} (a good|the best)|ranked)\b", re.IGNORECASE)
_REFINE = re.compile(r"\b(what about|how about|instead|actually|any (in|near|from)|anyone (in|near)|"
                     r"closer|closest|nearest|cheaper|cheapest|more affordable|smaller|bigger|"
                     r"also (in|near)|which of (these|those|them)|of (these|those|them)|"
                     r"narrow|filter|only (in|those|ones)|something (else|different)|other "
                     r"(options|ones)|more options|anything else)\b", re.IGNORECASE)
_ADD_MODE = re.compile(r"\b(also|as well|in addition|additionally|and another|another thing|"
                       r"on top of that|plus)\b", re.IGNORECASE)

# ---- needs vocabulary ----------------------------------------------------------------
_AMOUNT = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)\s?(k|thousand|m|million)?\b|"
                     r"\b(\d[\d,]*(?:\.\d+)?)\s?(k|thousand)\b", re.IGNORECASE)
_LIMITED = re.compile(r"\b(limited|small|tight|low|shoestring|modest|minimal) budget\b|can'?t afford|"
                      r"cannot afford|not much (money|budget)|on a budget|affordable|inexpensive|"
                      r"cheap(ly)?|low[- ]cost|bootstrapp", re.IGNORECASE)
_PROBONO = re.compile(r"\bpro bono\b|\bfree of charge\b|\bfor free\b|\bvolunteer (help|work)\b",
                      re.IGNORECASE)
_FLEX = re.compile(r"flexible budget|budget (isn'?t|is not) (an issue|a concern|a problem)|"
                   r"no budget (limit|constraints?)|money is no object", re.IGNORECASE)
_SIZE_SMALL = re.compile(r"\b(small|tiny|grassroots|all[- ]volunteer|one[- ]person|startup|"
                         r"start[- ]up)\b(?!\s+(budget|firm|agency|team|shop|consult\w*))", re.IGNORECASE)
_SIZE_LARGE = re.compile(r"\b(large|big|national|major|multi[- ]site|international)\b"
                         r"(?!\s+(budget|firm|agency))", re.IGNORECASE)
_SIZE_MED = re.compile(r"\b(mid[- ]?size[d]?|medium[- ]sized?|medium)\b", re.IGNORECASE)
_PREFS = (
    ("local", re.compile(r"\b(in[- ]person|local|nearby|near us|face[- ]to[- ]face|on[- ]?site)\b",
                         re.IGNORECASE)),
    ("remote_ok", re.compile(r"\b(remote|virtual|zoom|online is fine|doesn'?t have to be local|"
                             r"anywhere)\b", re.IGNORECASE)),
    ("small_firm", re.compile(r"\b(boutique|small (firm|agency|team|shop|consultancy)|"
                              r"independent consultant|solo (consultant|practitioner)|smaller)\b", re.IGNORECASE)),
)
_URGENT = re.compile(r"\b(urgent(ly)?|asap|immediately|right away|this (week|month)|rush|"
                     r"deadline|by (january|february|march|april|may|june|july|august|september|"
                     r"october|november|december|next month|end of (the )?(month|year|quarter)))\b",
                     re.IGNORECASE)
ORG_TYPES = ("food bank", "museum", "school", "university", "college", "hospital", "church",
             "animal shelter", "shelter", "library", "theater", "theatre", "symphony",
             "orchestra", "community foundation", "foundation", "clinic", "zoo", "ymca",
             "senior center", "youth center")
CAUSES = ("education", "health", "healthcare", "arts", "culture", "environment", "conservation",
          "youth", "children", "housing", "homeless", "hunger", "veterans", "seniors", "aging",
          "disability", "women", "immigrant", "refugee", "faith", "religious", "animal",
          "animals", "science", "community", "advocacy", "human services", "social services",
          "schools", "universities", "hospitals")
_NEED_WORDS = (STOPWORDS | {"budget", "dollar", "dollars", "k", "thousand", "million", "also",
                            "plus", "actually", "instead", "about", "what", "how", "which", "tell",
                            "more", "compare", "why", "please", "thanks", "thank", "yes", "no",
                            "ok", "okay", "sure", "just", "maybe", "like", "would", "could",
                            "have", "has", "had", "do", "does", "did", "am", "was", "were", "been",
                            "it", "this", "these", "those", "them", "one", "ones", "other",
                            "something", "else", "preferably", "ideally", "limited", "tight",
                            "low", "modest", "affordable", "cheap", "inexpensive", "local",
                            "remote", "virtual", "boutique", "firm", "agency", "urgent", "asap"})


@dataclass
class Extracted:
    services: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    locations: list[str] = field(default_factory=list)
    budget: Budget | None = None
    preferences: list[str] = field(default_factory=list)
    org_size: str | None = None
    org_type: str | None = None
    cause_terms: list[str] = field(default_factory=list)
    urgency: str | None = None
    ambiguous: list[str] = field(default_factory=list)  # partially matched categories
    add_mode: bool = False


def _parse_budget(t: str) -> Budget | None:
    if _PROBONO.search(t):
        return Budget("pro_bono")
    if _FLEX.search(t):
        return Budget("flexible")
    m = _AMOUNT.search(t)
    if m:
        num = (m.group(1) or m.group(3) or "").replace(",", "")
        unit = (m.group(2) or m.group(4) or "").lower()
        try:
            amt = float(num) * (1000 if unit in {"k", "thousand"} else
                                1_000_000 if unit in {"m", "million"} else 1)
        except ValueError:
            return None
        if 50 <= amt <= 50_000_000:
            return Budget("amount", int(amt))
    if _LIMITED.search(t):
        return Budget("limited")
    return None


class RuleBasedExtractor:
    def __init__(self, index: DirectoryIndex) -> None:
        self.index = index

    def extract(self, text: str, allow_ambiguous: bool = True) -> Extracted:
        ex = Extracted(add_mode=bool(_ADD_MODE.search(text)))
        places, rest = self.index.extract_locations(text)
        ex.locations = places
        ex.budget = _parse_budget(text)
        low = text.lower()
        for name, pat in _PREFS:
            if pat.search(text):
                ex.preferences.append(name)
        if _SIZE_SMALL.search(text):
            ex.org_size = "small"
        elif _SIZE_LARGE.search(text):
            ex.org_size = "large"
        elif _SIZE_MED.search(text):
            ex.org_size = "medium"
        ex.org_type = next((o for o in ORG_TYPES if re.search(rf"\b{re.escape(o)}s?\b", low)), None)
        ex.cause_terms = [c for c in CAUSES if re.search(rf"\b{re.escape(c)}\b", low)]
        m = _URGENT.search(text)
        ex.urgency = "urgent" if m else None

        # organisation-type phrases ("food bank") must not be read as services ("Banking")
        for o in sorted(ORG_TYPES, key=len, reverse=True):
            rest = re.sub(rf"\b{re.escape(o)}s?\b", " ", rest)
        # services: categories the wording clearly refers to
        cands = self.index.categories_for(rest)
        full_direct = [c for c in cands if c[1] >= 1.0 and c[2]]
        via_syn = [c for c in cands if c[1] >= 0.6 and not c[2]]
        chosen = full_direct or via_syn
        infos = {n: set(self.index._cat_phrases[n]) for n, _, _ in chosen}
        keep = [n for n, _, _ in chosen
                if not any(n != o and infos[n] < infos[o] for o in infos)]  # drop less specific
        ordered = [t for t in tokenize(rest)]
        pos_of = {t: i for i, t in reversed(list(enumerate(ordered)))}

        def position(name: str) -> int:
            info = set(self.index._cat_phrases[name])
            ps = [pos_of[t] for t in info if t in pos_of]
            from altrulist.directory.search import SYNONYMS
            for key, targets in SYNONYMS.items():
                kt = tokenize(key)
                if kt and all(k in pos_of for k in kt) and info & {
                        t for g in targets for t in tokenize(g)}:
                    ps.append(min(pos_of[k] for k in kt))
            return min(ps) if ps else 99

        ex.services = sorted(keep, key=lambda n: (position(n), n))[:3]
        if not ex.services and allow_ambiguous:
            partial = [n for n, cov, _ in cands if cov >= 0.5]
            ex.ambiguous = partial[:6] if len(partial) >= 2 else []
            if len(partial) == 1:
                ex.services = partial[:1]
        # leftover topical words become keywords (display forms)
        covered = set().union(*(infos.get(n, set(self.index._cat_phrases.get(n, [])))
                                for n in ex.services)) if ex.services else set()
        words = re.findall(r"[a-z0-9]+", re.sub(r"\$\s?[\d,.]+\s?(k|m)?", " ", rest.lower()))
        ex.keywords = []
        for w in words:
            st = stem(w)
            toks = tokenize(w)
            if (w in _NEED_WORDS or not toks or st in covered or w in CAUSES
                    or w in {t for o in ORG_TYPES for t in o.split()} or len(w) < 3
                    or w.isdigit()):
                continue
            if w not in ex.keywords:
                ex.keywords.append(w)
        return ex


def apply_extracted(needs: Needs, ex: Extracted, *, replace_topic: bool) -> None:
    """Merge newly extracted information into the session's working memory."""
    if ex.services or ex.keywords:
        if replace_topic and not ex.add_mode:
            needs.services, needs.keywords = list(ex.services), list(ex.keywords)
        else:
            needs.services += [s for s in ex.services if s not in needs.services]
            needs.keywords += [k for k in ex.keywords if k not in needs.keywords]
    if ex.locations:
        needs.locations = list(ex.locations)
    if ex.budget:
        needs.budget = ex.budget
    for p in ex.preferences:
        if p not in needs.preferences:
            needs.preferences.append(p)
    if ex.org_size:
        needs.org_size = ex.org_size
    if ex.org_type:
        needs.org_type = ex.org_type
    for c in ex.cause_terms:
        if c not in needs.cause_terms:
            needs.cause_terms.append(c)
    if ex.urgency:
        needs.urgency = ex.urgency


# ---- references ("the second one", "Grants Plus", "both") ---------------------------------
_SUFFIX = {"inc", "llc", "ltd", "co", "corp", "company", "the", "and", "of", "for", "consulting",
           "consultants", "group", "partners", "associates", "services", "solutions", "studio",
           "agency", "firm", "cpas", "cpa", "media", "hr"}


def _norm(s: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", s.lower()))


def resolve_references(text: str, index: DirectoryIndex, shown: list[int]) -> list[int]:
    """Listing ids the message refers to, in mention order: ordinals, plurals, or names."""
    t = _norm(text)
    out: list[int] = []

    def add(i: int) -> None:
        if i not in out:
            out.append(i)

    # names (any directory listing, shown ones first)
    by_id = {x.id: x for x in index.snapshot.listings}
    for lid in [*shown, *(i for i in by_id if i not in shown)]:
        name = _norm(by_id[lid].name)
        if not name:
            continue
        toks = [w for w in name.split() if w not in _SUFFIX]
        hits = sum(1 for w in toks if f" {w} " in f" {t} ")
        if f" {name} " in f" {t} " or (len(toks) >= 2 and hits == len(toks)):
            add(lid)
    # ordinals / plurals relative to what was shown
    if shown:
        m = re.search(r"\b(top|first)\s+(two|2|three|3)\b", t)
        if m:
            for i in shown[: 2 if m.group(2) in {"two", "2"} else 3]:
                add(i)
        for w in re.findall(rf"\b({_ORD_WORDS})\b", t):
            if w == "last":
                add(shown[-1])
            elif _ORD.get(w, 99) < len(shown):
                add(shown[_ORD[w]])
        for n in re.findall(r"(?:#|number |no )(\d)\b", text.lower()):
            if 1 <= int(n) <= len(shown):
                add(shown[int(n) - 1])
        if re.search(r"\b(both|all of (them|these|those)|all (three|four|five)|these|those|"
                     r"them|each)\b", t) and not out:
            for i in shown[:3]:
                add(i)
        if re.search(r"\b(that|this) one\b|\bit\b", t) and not out and len(shown) >= 1:
            add(shown[0])
    return out


@dataclass
class IntentResult:
    intent: str
    manipulation: str | None = None
    refs: list[int] = field(default_factory=list)
    extracted: Extracted | None = None
    fact_id: str | None = None


def classify(text: str, *, index: DirectoryIndex, extractor: RuleBasedExtractor,
             shown: list[int], pending_options: list[str], has_memory: bool) -> IntentResult:
    manip = detect_manipulation(text)
    if manip:
        return IntentResult(MANIPULATION, manipulation=manip)
    if _RESET.search(text):
        return IntentResult(RESET)
    if _MEMORY.search(text):
        return IntentResult(SHOW_MEMORY)
    words = len(text.split())
    if _GREET.match(text):
        return IntentResult(GREETING)
    if _THANKS.match(text) and words <= 8:
        return IntentResult(THANKS)
    if _BYE.match(text) and words <= 8:
        return IntentResult(BYE)
    if _ABOUT.search(text) and words <= 14:
        return IntentResult(ABOUT_TRULY)
    refs = resolve_references(text, index, shown)
    ex = extractor.extract(text)
    topical = bool(ex.services or ex.keywords or ex.ambiguous)
    if _VAGUE.match(text):
        return IntentResult(FIND, extracted=ex)
    if _OFFTOPIC.search(text) and not _HELP_VERBS.search(text):
        return IntentResult(UNRELATED, extracted=ex)

    if pending_options and not _COMPARE.search(text):  # answering a clarifying question
        picked = _pick_option(text, pending_options, index)
        if picked:
            ex.services = [picked]
            ex.ambiguous = []
            return IntentResult(FIND, refs=refs, extracted=ex)
    if asks_for_categories(text):
        return IntentResult(CATEGORIES)
    fm = match_fact(text)
    if fm and (fm.score >= 3 or not (ex.services or refs)):
        return IntentResult(SITE_HELP, fact_id=fm.fact.id)
    if _COMPARE.search(text) and (refs or len(shown) >= 2):
        return IntentResult(COMPARE, refs=refs, extracted=ex)
    if _EXPLAIN.search(text) and (refs or shown):
        return IntentResult(EXPLAIN, refs=refs, extracted=ex)
    if refs and (_DETAIL.search(text) or not ex.services):
        return IntentResult(DETAIL, refs=refs, extracted=ex)
    if (shown and _HELP_VERBS.search(text) and ex.keywords and not (ex.services or ex.ambiguous)
            and not (ex.locations or ex.budget or ex.preferences or ex.org_size)
            and not _REFINE.search(text)):
        return IntentResult(FIND, refs=refs, extracted=ex)  # a new, unrecognised request
    if shown and (_REFINE.search(text) or (
            not (ex.services or ex.ambiguous) and (ex.locations or ex.budget or ex.preferences
                                                   or ex.org_size or ex.cause_terms
                                                   or ex.keywords))):
        return IntentResult(REFINE, refs=refs, extracted=ex)
    if has_memory and not (ex.services or ex.ambiguous) and (
            ex.locations or ex.budget or ex.preferences or ex.org_size):
        return IntentResult(REFINE, refs=refs, extracted=ex)
    loose_only = ex.keywords and not (ex.services or ex.ambiguous) and not _HELP_VERBS.search(text)
    # only loose words and no request verb: search only if the directory knows them
    if loose_only and index.search(" ".join(ex.keywords), limit=1).status != "ok":
        return IntentResult(UNRELATED, extracted=ex)
    if topical or _HELP_VERBS.search(text):
        return IntentResult(FIND, refs=refs, extracted=ex)
    return IntentResult(UNRELATED, extracted=ex)


def _pick_option(text: str, options: list[str], index: DirectoryIndex) -> str | None:
    t = _norm(text)
    for w, i in _ORD.items():
        if re.search(rf"\b{w}\b", t) and i < len(options):
            return options[i]
    m = re.fullmatch(r"(?:option |number |no |#)?(\d)", t)
    if m and 1 <= int(m.group(1)) <= len(options):
        return options[int(m.group(1)) - 1]
    best, best_cov = None, 0.0
    toks = set(tokenize(text))
    for o in options:
        info = set(tokenize(o))
        cov = len(info & toks) / len(info) if info else 0.0
        if cov > best_cov:
            best, best_cov = o, cov
    return best if best_cov >= 0.5 else None
