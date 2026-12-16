"""Truly AI concierge.

Grounding design (vendors/services/listing details cannot be invented):
1. Candidates come ONLY from DirectoryIndex.search over the verified directory snapshot.
2. Every vendor fact shown to the user (name, categories, location, links, description snippet)
   is rendered by CODE from the snapshot ("cards"), never by the language model.
3. The language model, if used, only writes a short intro. It receives just the matched
   listings, must refer to vendors via ``{{listing:ID}}`` placeholders, and its output is
   rejected (replaced by a deterministic template) if it contains an unknown placeholder, any
   URL/email/phone number, the name of any listing that was not matched, or any capitalised term (possible invented
   vendor name) absent from the matched listings, category names and the user's own message.
4. If nothing matches, the model is not called at all (no invention possible, and no cost).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from altrulist.common import Settings, require_paid_api
from altrulist.directory import DirectoryIndex, Match, SearchResult

PLACEHOLDER_RE = re.compile(r"\{\{listing:(\d+)\}\}")
_URL_RE = re.compile(r"https?://|www\.", re.IGNORECASE)
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE_RE = re.compile(r"\d{3}[\s.)-]*\d{3}[\s.-]*\d{4}")
MAX_PROSE_CHARS = 1200

SYSTEM_PROMPT = (
    "You are Truly, the AltruList concierge. You will be given a nonprofit's request and a list "
    "of matching directory listings. Write at most three sentences introducing the matches. "
    "Refer to a vendor ONLY with its placeholder, e.g. {{listing:123}}. Never state facts, "
    "services, prices, contact details or links that are not in the provided data. Never "
    "mention any vendor that is not in the provided list."
)


class LLMBackend(Protocol):
    def reply(self, user_message: str, matches: Sequence[Match]) -> str: ...


class MockLLM:
    """Deterministic stand-in; makes no network calls and has no knowledge beyond ``matches``."""

    def reply(self, user_message: str, matches: Sequence[Match]) -> str:
        first = matches[0]
        terms = ", ".join(first.matched_terms[:3])
        text = (f"I found {len(matches)} AltruList provider{'s' if len(matches) != 1 else ''} "
                f"that may fit. {{{{listing:{first.listing.id}}}}} looks like the strongest match"
                + (f" (matched on: {terms})." if terms else "."))
        if len(matches) > 1:
            others = ", ".join(f"{{{{listing:{m.listing.id}}}}}" for m in matches[1:3])
            text += f" Also worth a look: {others}."
        return text


class AnthropicLLM:
    """Placeholder for the real backend. Gated; not implemented yet."""

    def __init__(self, settings: Settings) -> None:
        require_paid_api(settings)
        raise NotImplementedError("Anthropic backend is not implemented yet.")


_CAP_WORD_RE = re.compile(r"[A-Z][A-Za-z0-9'&-]*")
_WORD_RE = re.compile(r"[a-z0-9]+")
_SAFE_CAPS = {"altrulist", "truly", "i"}


def _vocab(*texts: str) -> set[str]:
    return {w for t in texts for w in _WORD_RE.findall(t.lower())}


def unknown_proper_nouns(shown: str, vocabulary: set[str]) -> list[str]:
    """Capitalised terms (not sentence-initial) that appear nowhere in the allowed vocabulary."""
    bad = []
    for m in _CAP_WORD_RE.finditer(shown):
        before = shown[: m.start()].rstrip()
        if not before or before[-1] in ".!?\n:":
            continue  # sentence-initial capital: ordinary grammar, not a name
        words = _WORD_RE.findall(m.group(0).lower())
        if words and not all(w in vocabulary or w in _SAFE_CAPS for w in words):
            bad.append(m.group(0))
    return bad


def validate_prose(
    text: str,
    matches: Sequence[Match],
    all_names: Sequence[str],
    allowed_vocab: Sequence[str] = (),
    user_message: str = "",
) -> str | None:
    """Return display text with placeholders resolved, or None if the prose is not grounded.

    Rejects: unknown placeholders; URLs/emails/phones; names of unmatched listings; and any
    capitalised term (i.e. a possible invented vendor/product name) that does not appear in the
    matched listings, the directory's category names, or the user's own message.
    """
    if not text or len(text) > MAX_PROSE_CHARS:
        return None
    by_id = {m.listing.id: m.listing.name for m in matches}
    ids = [int(i) for i in PLACEHOLDER_RE.findall(text)]
    if any(i not in by_id for i in ids):
        return None
    if _URL_RE.search(text) or _EMAIL_RE.search(text) or _PHONE_RE.search(text):
        return None
    shown = PLACEHOLDER_RE.sub(lambda m: by_id[int(m.group(1))], text)
    lowered = shown.lower()
    matched_names = {n.lower() for n in by_id.values()}
    for name in all_names:
        n = name.lower()
        if len(n) >= 4 and n not in matched_names and n in lowered:
            return None
    vocabulary = _vocab(user_message, *allowed_vocab, *by_id.values(),
                        *(c for m in matches for c in m.listing.categories),
                        *(m.listing.location for m in matches),
                        *(m.listing.service_area for m in matches))
    if unknown_proper_nouns(shown, vocabulary):
        return None
    return shown


def fallback_prose(matches: Sequence[Match]) -> str:
    n = len(matches)
    return (f"I found {n} AltruList provider{'s' if n != 1 else ''} that may fit your needs. "
            f"The best match is {matches[0].listing.name}.")


def _snippet(text: str, limit: int = 220) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "..."


def render_cards(result: SearchResult) -> str:
    """Code-generated vendor details. Authoritative; never produced by the language model."""
    lines: list[str] = []
    for i, m in enumerate(result.matches, 1):
        x = m.listing
        lines.append(f"{i}. {x.name}")
        if x.categories:
            lines.append(f"   Categories: {', '.join(x.categories)}")
        place = " | ".join(p for p in (x.location,
                                       f"Serves: {_snippet(x.service_area, 160)}"
                                       if x.service_area else "") if p)
        if place:
            lines.append(f"   Location: {place}")
        if result.requested_locations:
            asked = ", ".join(p.title() for p in result.requested_locations)
            note = {"local": f"in/serving {asked}",
                    "nationwide": f"serves nationwide (you asked about {asked})",
                    None: f"not listed as serving {asked}; shown because it fits your needs"}
            lines.append(f"   Area match: {note[m.location_match]}")
        if m.matched_terms:
            lines.append(f"   Matched on: {', '.join(m.matched_terms)}")
        if x.description:
            lines.append(f"   About: {_snippet(x.description)}")
        if x.url:
            lines.append(f"   AltruList listing: {x.url}")
        if x.website:
            lines.append(f"   Website: {x.website}")
        lines.append("")
    return "\n".join(lines).rstrip()


@dataclass
class TrulyResponse:
    text: str
    cards: str = ""
    status: str = "ok"
    matches: tuple[Match, ...] = ()
    prose_grounded: bool = True
    notes: list[str] = field(default_factory=list)


class Truly:
    def __init__(self, index: DirectoryIndex, llm: LLMBackend, limit: int = 5) -> None:
        self._index, self._llm, self._limit = index, llm, limit
        self._all_names = [x.name for x in index.snapshot.listings]
        self._categories = list(index.category_counts)
        self.history: list[tuple[str, str]] = []

    def ask(self, message: str) -> TrulyResponse:
        result = self._index.search(message, limit=self._limit)
        if result.status != "ok":
            text = result.message
            if result.status == "no_match":
                text += " Try different keywords, or browse the category list on AltruList."
            resp = TrulyResponse(text=text, status=result.status)
        else:
            raw = self._llm.reply(message, result.matches)
            shown = validate_prose(raw, result.matches, self._all_names, self._categories, message)
            resp = TrulyResponse(
                text=shown or fallback_prose(result.matches),
                cards=render_cards(result),
                matches=result.matches,
                prose_grounded=shown is not None,
            )
            if shown is None:
                resp.notes.append("Model text failed grounding checks; used a safe template.")
        self.history.append(("user", message))
        self.history.append(("truly", resp.text))
        return resp
