"""Relevance-ranked search over a directory Snapshot. Pure Python, no network, no LLM.

Everything returned is a Listing object from the snapshot, so recommendations cannot reference
vendors that are not in the verified directory data.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field

from .models import Listing, Snapshot

STOPWORDS = frozenset([
    "a", "an", "the", "and", "or", "of", "for", "to", "in", "on", "at", "by", "with", "from",
    "near", "around", "about", "our", "we", "us", "i", "my", "me", "need", "needs", "needed",
    "want", "looking", "look", "help", "find", "finding", "get", "who", "that", "can",
    "could", "would", "should", "is", "are", "be", "any", "some", "someone", "something",
    "please", "nonprofit", "nonprofits", "non", "profit", "organization", "organizations",
    "org", "provider", "providers", "expert", "experts", "company", "companies", "firm",
    "vendor", "vendors", "serving", "serve", "small", "large", "big", "new", "best", "good", "great", "anyone", "anybody", "somebody", "everyone",
    "anything", "everything",
])

# Query-expansion: user words -> category vocabulary that really exists in the directory.
SYNONYMS: dict[str, tuple[str, ...]] = {
    "lawyer": ("legal",), "attorney": ("legal",), "law": ("legal",),
    "accountant": ("accounting", "tax"), "cpa": ("accounting", "tax", "audit"),
    "audit": ("auditors",), "payroll": ("human resources", "finance"),
    "web": ("website",), "site": ("website",),
    "website": ("website design and development",), "wordpress": ("website",),
    "logo": ("design",), "brand": ("design", "communications"), "graphic": ("design",),
    "press": ("public relations",), "media": ("public relations", "social media"),
    "pr": ("public relations",), "marketing": ("communications",),
    "video": ("video production",), "film": ("video production",),
    "photo": ("photography",), "photographer": ("photography",),
    "hire": ("executive search", "human resources"), "recruit": ("executive search",),
    "recruiter": ("executive search",), "ceo": ("executive search",), "hr": ("human resources",),
    "donor": ("donor engagement", "fundraising"), "major gift": ("giving intelligence",),
    "prospect research": ("wealth screening", "giving intelligence"),
    "grant": ("grant writing", "grants management"), "writer": ("development writing",),
    "crm": ("database",), "software": ("database",), "data": ("database", "analytics"),
    "chatgpt": ("artificial intelligence",), "ai": ("artificial intelligence",),
    "artificial intelligence": ("ai",),
    "capital campaign": ("campaign management", "feasibility"),
    "capital": ("campaign management", "feasibility"),
    "board": ("governance", "training"), "governance": ("board",),
    "strategy": ("strategic planning",), "strategic": ("planning",),
    "email": ("direct response", "mailhouse"), "mail": ("mailhouse", "direct response"),
    "fundraiser": ("fundraising",), "gala": ("event planning", "auction"),
    "event": ("event planning",), "auction": ("auctions",), "crowdfunding": ("online fundraising",),
    "donation": ("online fundraising", "electronic giving"),
    "planned giving": ("planned giving",), "bequest": ("planned giving",),
    "investment": ("investments", "endowment"), "endowment": ("investments",),
    "merger": ("mergers and acquisitions",), "interim": ("interim development support",),
    "redesign": ("design", "website"), "rebrand": ("design", "communications"),
    "training": ("training",), "coach": ("coaching",), "mentor": ("coaching",),
}

_NATIONWIDE = {"nationwide", "national", "usa", "us", "worldwide", "remote", "virtual", "anywhere",
               "united states", "all 50 states"}

_STATES = {
    "AL": "alabama", "AK": "alaska", "AZ": "arizona", "AR": "arkansas", "CA": "california",
    "CO": "colorado", "CT": "connecticut", "DE": "delaware", "FL": "florida", "GA": "georgia",
    "HI": "hawaii", "ID": "idaho", "IL": "illinois", "IN": "indiana", "IA": "iowa",
    "KS": "kansas", "KY": "kentucky", "LA": "louisiana", "ME": "maine", "MD": "maryland",
    "MA": "massachusetts", "MI": "michigan", "MN": "minnesota", "MS": "mississippi",
    "MO": "missouri", "MT": "montana", "NE": "nebraska", "NV": "nevada", "NH": "new hampshire",
    "NJ": "new jersey", "NM": "new mexico", "NY": "new york", "NC": "north carolina",
    "ND": "north dakota", "OH": "ohio", "OK": "oklahoma", "OR": "oregon", "PA": "pennsylvania",
    "RI": "rhode island", "SC": "south carolina", "SD": "south dakota", "TN": "tennessee",
    "TX": "texas", "UT": "utah", "VT": "vermont", "VA": "virginia", "WA": "washington",
    "WV": "west virginia", "WI": "wisconsin", "WY": "wyoming", "DC": "district of columbia",
}
_ABBR_BY_NAME = {v: k.lower() for k, v in _STATES.items()}

_NE = {"maine", "new hampshire", "vermont", "massachusetts", "rhode island", "connecticut"}
_MIDATL = {"new york", "new jersey", "pennsylvania", "delaware", "maryland", "district of columbia"}
_SE = {"virginia", "west virginia", "north carolina", "south carolina", "georgia", "florida",
       "alabama", "mississippi", "tennessee", "kentucky", "louisiana", "arkansas"}
_MW = {"ohio", "michigan", "indiana", "illinois", "wisconsin", "minnesota", "iowa", "missouri",
       "north dakota", "south dakota", "nebraska", "kansas"}
_SW = {"arizona", "new mexico", "texas", "oklahoma"}
_W = {"california", "oregon", "washington", "nevada", "utah", "idaho", "montana", "wyoming",
      "colorado", "alaska", "hawaii"}
REGION_STATES: dict[str, frozenset[str]] = {
    "new england": frozenset(_NE), "midwest": frozenset(_MW), "southwest": frozenset(_SW),
    "southeast": frozenset(_SE), "mid atlantic": frozenset(_MIDATL),
    "northeast": frozenset(_NE | _MIDATL), "pacific northwest": frozenset({"washington", "oregon"}),
    "west coast": frozenset({"california", "oregon", "washington"}),
    "east coast": frozenset(_NE | _MIDATL | {"virginia", "north carolina", "south carolina",
                                              "georgia", "florida", "maryland", "delaware"}),
    "great lakes": frozenset({"ohio", "michigan", "indiana", "illinois", "wisconsin", "minnesota",
                              "new york", "pennsylvania"}),
}
# Sub-state regions: (state, place names that place a vendor inside the region)
SUBREGIONS: dict[str, tuple[str, frozenset[str]]] = {
    "southern california": ("california", frozenset({
        "southern california", "socal", "orange county", "los angeles", "san diego",
        "inland empire", "riverside", "san bernardino", "ventura", "irvine", "costa mesa", "tustin",
        "long beach", "pasadena", "anaheim", "santa ana", "vista", "carlsbad", "oceanside",
        "newport beach", "santa monica", "glendale", "burbank", "torrance", "temecula",
        "encinitas", "la jolla", "escondido", "huntington beach", "fullerton", "oxnard",
        "santa barbara", "palm springs", "laguna", "mission viejo", "san clemente"})),
    "northern california": ("california", frozenset({
        "northern california", "norcal", "bay area", "san francisco", "oakland", "san jose",
        "sacramento", "berkeley", "palo alto", "marin", "sonoma", "napa", "santa rosa",
        "fresno", "santa cruz", "redwood city", "walnut creek"})),
    "bay area": ("california", frozenset({
        "bay area", "san francisco", "oakland", "san jose", "berkeley", "palo alto", "marin",
        "redwood city", "walnut creek", "fremont", "santa clara", "san mateo"})),
}
LOCAL_FACTOR_STATE = 1.0


GENERIC_CATEGORY_WORDS = frozenset({"servic", "consult"})  # stems of filler words in names
W_CATEGORY, W_NAME, W_DESC, W_SPEC = 3.0, 2.5, 1.0, 1.5
EXPANSION_WEIGHT = 0.6
CATEGORY_PHRASE_BONUS = 4.0
OUT_OF_AREA_FACTOR = 0.6
LOCAL_FACTOR, NATIONWIDE_FACTOR = 1.5, 1.15


def stem(word: str) -> str:
    """Tiny, deterministic stemmer applied identically to queries and listings."""
    w = word
    if w.endswith("ies") and len(w) > 4:
        w = w[:-3] + "y"
    elif w.endswith("sses"):
        w = w[:-2]
    elif w.endswith("s") and not w.endswith(("ss", "us", "is")) and len(w) > 3:
        w = w[:-1]
    for suf in ("ing", "er", "ion"):
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            w = w[: -len(suf)]
            break
    if w.endswith("e") and len(w) > 3:
        w = w[:-1]
    return w


def tokenize(text: str, *, keep_stopwords: bool = False) -> list[str]:
    toks = _words(text)
    return [stem(t) for t in toks if (keep_stopwords or t not in STOPWORDS) and len(t) >= 2]


_WORD_PATTERN = r"[a-z0-9]+(?:['\u2019][a-z]+)?"


def _words(text: str) -> list[str]:
    """Lower-case words; a trailing contraction/possessive is dropped (we're -> we)."""
    return [t.split("'")[0].split("\u2019")[0] for t in re.findall(_WORD_PATTERN, text.lower())]


@dataclass(frozen=True)
class Match:
    listing: Listing
    score: float
    matched_terms: tuple[str, ...]
    matched_categories: tuple[str, ...] = ()
    location_match: str | None = None  # "local" | "nationwide" | None (when a place was asked)


@dataclass(frozen=True)
class SearchResult:
    query: str
    status: str  # "ok" | "no_match" | "empty_category" | "empty_query"
    matches: tuple[Match, ...] = ()
    message: str = ""
    requested_locations: tuple[str, ...] = ()
    empty_categories: tuple[str, ...] = field(default_factory=tuple)


@dataclass
class _Doc:
    listing: Listing
    cat_tokens: set[str]
    name_tokens: set[str]
    desc_tf: Counter[str]
    spec_tf: Counter[str]
    places: set[str]  # lower-case city / region / abbreviation / service-area items
    nationwide: bool
    state: str = ""  # lower-case state name ("" if unknown)
    sa_text: str = ""  # lower-case service-area text


class DirectoryIndex:
    def __init__(self, snapshot: Snapshot) -> None:
        self.snapshot = snapshot
        self._docs = [self._build(x) for x in snapshot.listings]
        n = len(self._docs)
        df: Counter[str] = Counter()
        for d in self._docs:
            df.update(d.cat_tokens | d.name_tokens | set(d.desc_tf) | set(d.spec_tf))
        self._idf = {t: math.log(1 + n / (1 + c)) for t, c in df.items()}
        self._df = df
        self._n = n
        counts: Counter[str] = Counter()
        for x in snapshot.listings:
            counts.update(x.categories)
        known = {c.name for c in snapshot.categories}
        self.category_counts: dict[str, int] = {c.name: counts.get(c.name, 0)
                                                for c in snapshot.categories}
        for name, cnt in counts.items():  # categories seen on listings but not in the category API
            if name not in known:
                self.category_counts[name] = cnt
        self._cat_phrases = {name: tokenize(name) for name in self.category_counts}
        self._place_vocab = set().union(*(d.places for d in self._docs)) if self._docs else set()

    # ---- indexing ---------------------------------------------------------------------
    @staticmethod
    def _build(x: Listing) -> _Doc:
        places: set[str] = set()
        for p in (x.city, x.region):
            if p:
                places.add(" ".join(_words(p)))
        region = " ".join(_words(x.region))
        if region in _ABBR_BY_NAME:
            places.add(_ABBR_BY_NAME[region])
        if region.upper() in _STATES:
            places.add(_STATES[region.upper()])
        sa_items = [" ".join(_words(s)) for s in re.split(r"[,;/|]", x.service_area) if s.strip()]
        places.update(sa_items)
        nationwide = any(s in _NATIONWIDE or set(s.split()) & {"nationwide", "national", "remote"}
                         for s in sa_items)
        state = _STATES.get(x.region.strip().upper()) or (region if region in _ABBR_BY_NAME else "")
        return _Doc(
            state=state, sa_text=" ".join(_words(x.service_area)),
            listing=x,
            cat_tokens={t for c in x.categories for t in tokenize(c)},
            name_tokens=set(tokenize(x.name)),
            desc_tf=Counter(tokenize(x.description)),
            spec_tf=Counter(tokenize(" ".join(t for _, t in x.service_details))),
            places={p for p in places if p},
            nationwide=nationwide,
        )

    def doc_fraction(self, word: str) -> float:
        """Share of listings whose profile uses this word (0 = unknown to the directory)."""
        toks = tokenize(word)
        if not toks or not self._n:
            return 0.0
        return self._df.get(toks[0], 0) / self._n

    # ---- query parsing ----------------------------------------------------------------
    def _extract_locations(self, query: str) -> tuple[list[str], str]:
        """Pull recognised place names out of the query; return (places, remaining_text)."""
        found_regions: list[str] = []
        low_q = query.lower()
        for phrase in sorted([*SUBREGIONS, *REGION_STATES], key=len, reverse=True):
            if re.search(rf"\b{re.escape(phrase)}\b", low_q):
                found_regions.append(phrase)
                query = re.sub(rf"(?i)\b{re.escape(phrase)}\b", " ", query)
                low_q = query.lower()
        if "socal" in low_q.split():
            found_regions.append("southern california")
            query = re.sub(r"(?i)\bsocal\b", " ", query)
        words = _words(query)
        raw = re.findall(_WORD_PATTERN.replace("a-z", "A-Za-z") + "|,", query)
        used = [False] * len(words)
        found: list[str] = []
        for n in (3, 2, 1):  # longest phrase first
            for i in range(len(words) - n + 1):
                if any(used[i:i + n]):
                    continue
                phrase = " ".join(words[i:i + n])
                known = phrase in self._place_vocab or phrase in _STATES.values()
                if known and len(phrase) > 2 and not (n == 1 and phrase in STOPWORDS):
                    found.append(phrase)
                    used[i:i + n] = [True] * n
        # state abbreviations: UPPERCASE, and following "," / "in" / "near", or at the end
        wi = 0
        for k, tok in enumerate(raw):
            if tok == ",":
                continue
            if (tok.isupper() and tok in _STATES and not used[wi]
                    and (k == len(raw) - 1 or (k > 0 and (raw[k - 1] == ","
                                                          or raw[k - 1].lower() in
                                                          {"in", "near", "around", "from"})))):
                found.append(_STATES[tok])
                used[wi] = True
            wi += 1
        rest = " ".join(w for w, u in zip(words, used, strict=True) if not u)
        return list(dict.fromkeys([*found_regions, *found])), rest

    def _location_match(self, d: _Doc, wanted: list[str]) -> str | None:
        partial = False
        for place in wanted:
            if place in SUBREGIONS:
                state, markers = SUBREGIONS[place]
                city = " ".join(_words(d.listing.city))
                if (city in markers or place in d.sa_text
                        or any(f" {m} " in f" {d.sa_text} " for m in markers)):
                    return "local"
                partial = partial or d.state == state
                continue
            if place in REGION_STATES:
                if d.state in REGION_STATES[place] or place in d.sa_text:
                    return "local"
                continue
            variants = {place, _ABBR_BY_NAME.get(place, place)}
            if d.places & variants:
                return "local"
        if partial:
            return "state"  # same state as the requested region, but the region isn't confirmed
        return "nationwide" if d.nationwide else None

    # ---- search -----------------------------------------------------------------------
    def extract_locations(self, query: str) -> tuple[list[str], str]:
        return self._extract_locations(query)

    @staticmethod
    def expand(terms: list[str], display: dict[str, str] | None = None) -> dict[str, float]:
        """Synonym expansion (stem -> weight) using only real directory vocabulary."""
        out: dict[str, float] = {}
        for key, targets in SYNONYMS.items():
            key_toks = tokenize(key)
            if key_toks and all(t in terms for t in key_toks):
                for tgt in targets:
                    for w in _words(tgt):
                        for t in tokenize(w):
                            if t not in terms:
                                out[t] = EXPANSION_WEIGHT
                                if display is not None:
                                    display.setdefault(t, w)
        return out

    def categories_for(self, text: str) -> list[tuple[str, float, bool]]:
        """Directory categories the text refers to: (name, coverage 0..1, from_original_words).

        Coverage is the share of a category's informative words found among the text's words
        (or, with lower confidence, their synonyms).
        """
        _, rest = self._extract_locations(text)
        terms = set(tokenize(rest))
        expanded = terms | set(self.expand(list(terms)))
        out = []
        for name, ph in self._cat_phrases.items():
            info = set(ph) - GENERIC_CATEGORY_WORDS
            if not info:
                continue
            direct = len(info & terms) / len(info)
            via = len(info & expanded) / len(info)
            if via >= 0.5:
                score = direct if direct >= via else max(direct, via * EXPANSION_WEIGHT)
                out.append((name, round(score, 3), direct >= via))
        return sorted(out, key=lambda x: (-x[1], x[0]))

    def search(self, query: str, limit: int = 5) -> SearchResult:
        if not query.strip() or not tokenize(query):
            return SearchResult(query, "empty_query",
                                message="Please describe the kind of help your nonprofit needs.")
        places, rest = self._extract_locations(query)
        terms = list(dict.fromkeys(tokenize(rest)))
        display: dict[str, str] = {}
        for w in _words(rest):
            for st in tokenize(w):
                display.setdefault(st, w)
        expansions = self.expand(terms, display)

        query_phrase = " ".join(tokenize(rest))
        matches: list[Match] = []
        for d in self._docs:
            score, matched = 0.0, []
            for t, qw in [(t, 1.0) for t in terms] + list(expansions.items()):
                idf = self._idf.get(t)
                if idf is None:
                    continue
                s = 0.0
                if t in d.cat_tokens:
                    s += W_CATEGORY
                if t in d.name_tokens:
                    s += W_NAME
                if t in d.desc_tf:
                    s += W_DESC * (1 + math.log(d.desc_tf[t]))
                if t in d.spec_tf:
                    s += W_SPEC * (1 + math.log(d.spec_tf[t]))
                if s:
                    score += qw * idf * s
                    matched.append(t)
            matched_cats = tuple(
                c for c in d.listing.categories
                if (ph := " ".join(self._cat_phrases.get(c, []))) and ph in query_phrase)
            score += CATEGORY_PHRASE_BONUS * len(matched_cats)
            topical = bool(matched)
            if terms and topical and not matched_cats:
                # relevance floor: a lone weak word in a description is not a recommendation
                hits = sum(1 for t in terms if t in matched)
                strong = bool(set(matched) & (d.cat_tokens | d.name_tokens))
                if not (strong or hits >= 2 or hits / len(terms) >= 0.5):
                    continue
            if terms and topical:
                covered = sum(1 for t in terms if t in matched) / len(terms)
                score *= 0.3 + 0.7 * covered  # matching more of what was asked matters most
            loc = self._location_match(d, places) if places else None
            if places:
                if not terms:  # location-only query: show vendors in/serving that place
                    if loc is None:
                        continue
                    score = 1.0
                    topical = True
                elif topical:
                    score *= {"local": LOCAL_FACTOR, "nationwide": NATIONWIDE_FACTOR,
                                       "state": NATIONWIDE_FACTOR}.get(
                        loc or "", OUT_OF_AREA_FACTOR)
            if topical and score > 0:
                matches.append(Match(d.listing, round(score, 3),
                                     tuple(dict.fromkeys(display.get(t, t) for t in matched)),
                                     matched_cats, loc))
        matches.sort(key=lambda m: (-m.score, m.listing.name.lower(), m.listing.id))
        top = tuple(matches[: max(0, limit)])
        if top:
            return SearchResult(query, "ok", top, requested_locations=tuple(places))

        empties = tuple(
            name for name, cnt in self.category_counts.items()
            if cnt == 0 and (ph := self._cat_phrases.get(name))
            and (set(ph) - GENERIC_CATEGORY_WORDS <= set(terms) | set(expansions)
                 and set(ph) - GENERIC_CATEGORY_WORDS
                 or " ".join(ph) in query_phrase))
        if empties:
            return SearchResult(
                query, "empty_category", empty_categories=empties,
                requested_locations=tuple(places),
                message=("AltruList doesn't have any listed providers yet in: "
                         + ", ".join(empties) + "."))
        return SearchResult(query, "no_match", requested_locations=tuple(places),
                            message="No listed AltruList providers match that request.")
