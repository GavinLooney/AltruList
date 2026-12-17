"""Turn a Truly `Reply` into the JSON the widget renders.

Everything here is data only; the browser inserts it with textContent (never innerHTML), and links
are limited to http(s) URLs taken from directory listings.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from altrulist.truly.dialogue import DISCLAIMER, Reply
from altrulist.truly.matching import Recommendation
from altrulist.truly.profile import LEVEL_TEXT
from altrulist.truly.render import _differences, _first_detail, _where

MAX_SERVICES_SHOWN = 8


def safe_url(url: str) -> str:
    """Only plain http(s) URLs without embedded credentials survive."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return ""
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username \
            or parts.password or len(url) > 500 or any(c in url for c in " \t\r\n<>\"'"):
        return ""
    return url.strip()


def _shared_limits(recs: tuple[Recommendation, ...]) -> list[str]:
    if len(recs) < 2:
        return []
    return [x for x in recs[0].limitations if all(x in r.limitations for r in recs[1:])]


def card(rec: Recommendation, skip: frozenset[str] = frozenset()) -> dict[str, object]:
    x, c = rec.listing, rec.credibility
    return {
        "id": x.id,
        "name": x.name,
        "fit": rec.fit_label,
        "services": list(x.categories[:MAX_SERVICES_SHOWN]),
        "services_more": max(0, len(x.categories) - MAX_SERVICES_SHOWN),
        "location": x.location,
        "serves": x.service_area.removeprefix("Serves:").strip()[:140],
        "reasons": list(rec.reasons),
        "limitations": [m for m in rec.limitations if m not in skip],
        "credibility": {
            "level": c.level,
            "label": LEVEL_TEXT.get(c.level, c.level),
            "summary": c.summary,
            "evidence": list(c.independent_evidence),
            "claims": list(c.vendor_claims),
            "gaps": list(c.gaps),
            "conflicts": list(c.conflicts),
        },
        "listing_url": safe_url(x.url),
        "website": safe_url(x.website),
    }


def compare_table(recs: tuple[Recommendation, ...]) -> dict[str, object]:
    def row(label: str, fn) -> dict[str, object]:
        return {"label": label, "values": [fn(r) for r in recs]}

    def reviews(r: Recommendation) -> str:
        p = r.profile
        return (f"{p.rating_count} review(s), average {p.rating:.1f}/5" if p.rating_count
                else "None yet")

    return {
        "names": [r.listing.name for r in recs],
        "ids": [r.listing.id for r in recs],
        "rows": [
            row("Fit", lambda r: r.fit_label),
            row("Services", lambda r: ", ".join(r.listing.categories) or "None listed"),
            row("Location", lambda r: _where(r) or "Not listed"),
            row("Specialty (vendor-written)", lambda r: _first_detail(r, r.matched_services)),
            row("Nonprofit experience (vendor-written)",
                lambda r: r.profile.nonprofit_claims[0] if r.profile.nonprofit_claims
                else "Not stated in the profile"),
            row("Credentials claimed (unverified)",
                lambda r: ", ".join(r.profile.credential_claims) or "None stated"),
            row("Pricing", lambda r: "Not published in the directory"
                + (f" (profile says: {', '.join(r.profile.pricing_language)})"
                   if r.profile.pricing_language else "")),
            row("Reviews on AltruList", reviews),
            row("Profile last updated", lambda r: f"{r.profile.last_updated:%Y-%m}"
                if r.profile.last_updated else "Unknown"),
            row("Credibility evidence", lambda r: r.credibility.summary),
        ],
        "differences": _differences(list(recs)),
        "links": [safe_url(r.listing.url) for r in recs],
    }


def reply_payload(reply: Reply, *, ok: bool = True) -> dict[str, object]:
    """JSON-ready dict for one assistant message."""
    recs = reply.recommendations
    out: dict[str, object] = {"kind": reply.kind, "quick_replies": list(reply.quick_replies),
                              "needs": reply.needs, "notes": list(reply.notes)}
    if reply.rfp_ready:
        out["rfp"] = {"formats": ["md", "html", "txt"]}
    if reply.sources:
        out["sources"] = [{"label": lbl, "url": safe_url(u), "type": t} for lbl, u, t in reply.sources
                          if safe_url(u)]
    if reply.compat:
        out["compat"] = reply.compat
    if reply.table:
        out["compare"] = reply.table
    if not recs:
        out["text"] = reply.text
        return out
    shared = _shared_limits(recs) if reply.kind in {"find", "compare"} else []
    out["text"] = reply.intro
    out["extras"] = [*reply.extras, *shared]
    out["cards"] = [card(r, frozenset(shared)) for r in recs]
    if reply.kind == "compare":
        out["compare"] = compare_table(recs)
        out["cards"] = []  # the table replaces the cards
    elif reply.kind in {"detail", "explain"} and reply.body:
        out["body"] = reply.body.replace(DISCLAIMER, "").strip()
    return out
