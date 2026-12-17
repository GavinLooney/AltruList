"""Widget branding. Defaults are neutral; override with a JSON file (TRULY_BRANDING_FILE)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_FONT = re.compile(r"^[A-Za-z0-9 ,'\"_-]{1,120}$")


@dataclass(frozen=True)
class Branding:
    name: str = "Truly"
    tagline: str = "Find nonprofit service providers"
    primary_color: str = "#1f6f5c"
    accent_color: str = "#f2a900"
    text_color: str = "#1d2b2a"
    background_color: str = "#ffffff"
    font_family: str = "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"
    launcher_label: str = "Ask Truly"
    position: str = "right"  # right | left
    welcome: str = ("Hi, I'm Truly. I help nonprofits find service providers listed on AltruList. "
                    "What kind of help do you need?")
    suggestions: tuple[str, ...] = field(default_factory=lambda: (
        "I need a grant writer", "Help with our website", "Compare two providers",
        "How do I list my business?"))
    logo_text: str = "T"

    @classmethod
    def from_dict(cls, raw: dict[str, object]) -> Branding:
        """Validate every field; invalid values fall back to the default (never reach CSS/DOM)."""
        d = cls()
        kw: dict[str, object] = {}
        for k in ("primary_color", "accent_color", "text_color", "background_color"):
            v = raw.get(k)
            if isinstance(v, str) and _COLOR.match(v):
                kw[k] = v
        v = raw.get("font_family")
        if isinstance(v, str) and _FONT.match(v):
            kw["font_family"] = v
        for k, limit in (("name", 40), ("tagline", 120), ("launcher_label", 30),
                         ("welcome", 400), ("logo_text", 2)):
            v = raw.get(k)
            if isinstance(v, str) and v.strip():
                kw[k] = v.strip()[:limit]
        if raw.get("position") in {"left", "right"}:
            kw["position"] = raw["position"]
        sug = raw.get("suggestions")
        if isinstance(sug, list):
            kw["suggestions"] = tuple(str(x).strip()[:80] for x in sug[:6] if str(x).strip())
        return cls(**{**d.__dict__, **kw})

    @classmethod
    def load(cls, path: str | Path | None) -> Branding:
        if not path:
            return cls()
        try:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        return cls.from_dict(raw) if isinstance(raw, dict) else cls()

    def public(self) -> dict[str, object]:
        d = dict(self.__dict__)
        d["suggestions"] = list(self.suggestions)
        return d
