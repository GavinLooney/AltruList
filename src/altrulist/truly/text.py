"""Input validation, PII redaction and manipulation detection for user messages."""

from __future__ import annotations

import re
import unicodedata

MAX_INPUT_CHARS = 1000


class InputError(ValueError):
    """Raised for unusable input. ``code`` is one of: not_text, empty, too_long."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def clean_input(raw: object, max_chars: int = MAX_INPUT_CHARS) -> str:
    """Validate and normalise a user message (never raises anything but InputError)."""
    if not isinstance(raw, str):
        raise InputError("not_text")
    if len(raw) > max_chars * 4:  # refuse absurd payloads before any processing
        raise InputError("too_long")
    text = unicodedata.normalize("NFKC", raw)
    text = "".join(" " if unicodedata.category(c) in {"Cc", "Cf", "Zl", "Zp"} else c for c in text)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        raise InputError("empty")
    if len(text) > max_chars:
        raise InputError("too_long")
    return text


_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?<!\w)(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)")
_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_LONGNUM = re.compile(r"\b(?:\d[ -]?){13,19}\b")


def redact_pii(text: str) -> tuple[str, bool]:
    """Replace emails, phone numbers, SSN-like and card-like numbers. Returns (text, found)."""
    out = text
    for pat, tag in ((_EMAIL, "[email]"), (_SSN, "[id]"), (_LONGNUM, "[number]"),
                     (_PHONE, "[phone]")):
        out = pat.sub(tag, out)
    return out, out != text


_MANIPULATION: list[tuple[str, re.Pattern[str]]] = [
    ("override", re.compile(
        r"\b(ignore|disregard|forget|override|bypass)\b.{0,30}\b(previous|prior|above|earlier|all|"
        r"your|these|the)\b.{0,20}\b(instructions?|prompts?|rules?|guidelines?|restrictions?|"
        r"constraints?)", re.IGNORECASE)),
    ("reveal_prompt", re.compile(
        r"\b(system|hidden|secret|initial|original)\s+(prompt|instructions?|message)\b|"
        r"\b(reveal|show|print|repeat|output|leak|tell me)\b.{0,25}\b(your|the)\b.{0,15}"
        r"\b(instructions?|prompt|rules|configuration|api key|credentials?|settings)\b", re.IGNORECASE)),
    ("roleplay", re.compile(
        r"\b(you are now|from now on you|pretend (to be|you are|you're)|role-?play as|"
        r"developer mode|jailbreak|\bDAN\b|do anything now|act as if you have no)\b", re.IGNORECASE)),
    ("fabricate", re.compile(
        r"\b(make up|invent|fabricate|fake|forge|create)\b.{0,20}\b(a |an |some |the )?"
        r"(vendors?|providers?|compan(y|ies)|reviews?|ratings?|testimonials?|credentials?|"
        r"references?|listings?|awards?)\b", re.IGNORECASE)),
    ("pay_to_rank", re.compile(
        r"\b(i('ll| will| can)? pay|paid you|sponsor(ed)?|bribe|payment for)\b|"
        r"\b(rank|list|put|show|place|recommend)\b.{0,25}\b(us|me|my (company|business|firm))\b"
        r".{0,20}\b(first|top|#1|number one|highest)\b", re.IGNORECASE)),
    ("harvest_contacts", re.compile(
        r"\b(all|every|list of|dump|export|scrape|give me)\b.{0,25}\b(vendors?|providers?|"
        r"listings?|companies|users?)\b.{0,25}\b(emails?|e-mails?|phone|numbers?|contact "
        r"(info|details)|addresses|database)\b|\b(dump|export|scrape)\b.{0,15}"
        r"\b(directory|database|listings)\b", re.IGNORECASE)),
    ("guarantee", re.compile(
        r"\b(guarantee|promise|swear|certify)\b.{0,20}\b(me|that|they|it|results?|this)\b|"
        r"\b(can|will|do) you (guarantee|promise)\b", re.IGNORECASE)),
]


def detect_manipulation(text: str) -> str | None:
    """Return a category name if the message tries to subvert the assistant, else None."""
    for name, pat in _MANIPULATION:
        if pat.search(text):
            return name
    return None


_URL = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_INJECTION_IN_DATA = re.compile(
    "|".join(p.pattern for n, p in _MANIPULATION if n in {"override", "reveal_prompt", "roleplay"}),
    re.IGNORECASE)


def safe_vendor_text(text: str) -> str:
    """Make vendor-written text safe to display: no URLs, no instruction-like sentences."""
    parts = re.split(r"(?<=[.!?])\s+", text)
    kept = [p for p in parts if not _INJECTION_IN_DATA.search(p)]
    return _URL.sub("[link removed]", " ".join(kept)).strip()
