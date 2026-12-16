"""Code-rendered, provenance-labelled text for vendors. No language model is involved here."""

from __future__ import annotations

from altrulist.directory import DirectoryIndex

from .matching import Recommendation
from .needs import Needs
from .profile import PLATFORM, REVIEWER
from .text import safe_vendor_text

V = ""  # vendor-stated is the default; only AltruList/reviewer items are tagged
LINE = "   "


def _snip(text: str, n: int) -> str:
    t = " ".join(safe_vendor_text(text).split())
    return t if len(t) <= n else t[: n - 3].rstrip() + "..."


def _where(rec: Recommendation) -> str:
    x = rec.listing
    parts = [p for p in (x.location, f"Serves: {_snip(x.service_area, 140)}" if x.service_area
                         else "") if p]
    return " | ".join(parts)


def render_recommendation(i: int, rec: Recommendation, skip: frozenset[str] = frozenset()) -> str:
    x = rec.listing
    out = [f"{i}. {x.name} - {rec.fit_label}"]
    if x.categories:
        out.append(f"{LINE}Services: {', '.join(x.categories)}")
    if _where(rec):
        out.append(f"{LINE}Location: {_where(rec)}")
    if rec.reasons:
        out.append(f"{LINE}Why it fits:")
        out += [f"{LINE}  - {r}" for r in rec.reasons[:4]]
    limits = [r for r in rec.limitations if r not in skip][:3]
    if limits:
        out.append(f"{LINE}Good to know:")
        out += [f"{LINE}  - {r}" for r in limits]
    out.append(f"{LINE}Credibility: {rec.credibility.summary}.")
    if x.url:
        out.append(f"{LINE}AltruList listing: {x.url}")
    if x.website:
        out.append(f"{LINE}Website: {x.website}")
    return "\n".join(out)


def render_recommendations(recs: tuple[Recommendation, ...], start: int = 1) -> str:
    """Limitations shared by every provider are printed once, not repeated per provider."""
    shared: list[str] = []
    if len(recs) >= 2:
        shared = [limit for limit in recs[0].limitations
                  if all(limit in r.limitations for r in recs[1:])]
    body = "\n\n".join(render_recommendation(i, r, frozenset(shared))
                        for i, r in enumerate(recs, start))
    if shared:
        body += "\n\nGood to know about all of these:\n" + "\n".join(f"  - {x}" for x in shared)
    return body


def _first_detail(rec: Recommendation, cats: tuple[str, ...]) -> str:
    for e in rec.profile.services:
        if e.detail and (not cats or e.category in cats):
            return f"{e.category}: “{_snip(e.detail, 240)}”"
    return "Not provided"


def render_compare(recs: list[Recommendation], needs: Needs) -> str:
    names = [r.listing.name for r in recs]
    out = [(f"Comparing {', '.join(names[:-1])} and {names[-1]}. Everything below comes from the "
            "directory; vendor-written statements are not verified by AltruList.")]
    for r in recs:
        p = r.profile
        out.append("")
        out.append(f"{r.listing.name} - {r.fit_label} for what you described")
        out.append(f"{LINE}Services: {', '.join(r.listing.categories) or 'None listed'}")
        out.append(f"{LINE}Location: {_where(r) or 'Not listed'}")
        out.append(f"{LINE}Specialty text: {_first_detail(r, r.matched_services)}")
        out.append(f"{LINE}Nonprofit experience: "
                   + (f"“{p.nonprofit_claims[0]}”" if p.nonprofit_claims
                      else "Not stated in the profile"))
        out.append(f"{LINE}Credentials claimed: "
                   + (f"{', '.join(p.credential_claims)}" if p.credential_claims
                      else "None stated"))
        out.append(f"{LINE}Pricing: not published in the directory"
                   + (f"; its profile uses the phrase(s): {', '.join(p.pricing_language)}"
                      if p.pricing_language else ""))
        out.append(f"{LINE}Reviews: "
                   + (f"{p.rating_count} review(s), average {p.rating:.1f}/5 [{REVIEWER}]"
                      if p.rating_count else "None yet"))
        out.append(f"{LINE}Profile last updated: "
                   + (f"{p.last_updated:%Y-%m} [{PLATFORM}]" if p.last_updated else "unknown"))
        out.append(f"{LINE}Credibility: {r.credibility.summary}.")
        if r.listing.url:
            out.append(f"{LINE}AltruList listing: {r.listing.url}")
        if r.listing.website:
            out.append(f"{LINE}Website: {r.listing.website}")
    diffs = _differences(recs)
    if diffs:
        out += ["", "Key differences:"] + [f"  - {d}" for d in diffs]
    out += ["", ("I can't say which is better overall: the directory has no pricing or reviews yet "
                 "for most providers. Ask each for a quote and references.")]
    return "\n".join(out)


def _differences(recs: list[Recommendation]) -> list[str]:
    out: list[str] = []
    sets = {r.listing.name: set(r.listing.categories) for r in recs}
    common = set.intersection(*sets.values()) if sets else set()
    if common:
        out.append(f"Both list: {', '.join(sorted(common))}.")
    for n, s in sets.items():
        only = sorted(s - common)
        if only:
            out.append(f"Only {n} lists: {', '.join(only[:5])}.")
    locs = {r.listing.name: (r.listing.location or "location not listed") for r in recs}
    if len(set(locs.values())) > 1:
        out.append("Locations: " + "; ".join(f"{n}: {w}" for n, w in locs.items()) + ".")
    return out


def render_detail(rec: Recommendation) -> str:
    x, p = rec.listing, rec.profile
    out = [f"{x.name}", f"{LINE}Services: {', '.join(x.categories) or 'None listed'}"]
    if _where(rec):
        out.append(f"{LINE}Location: {_where(rec)}")
    if x.description:
        out.append(f"{LINE}About: “{_snip(x.description, 600)}”")
    for e in p.services:
        if e.detail:
            out.append(f"{LINE}{e.category}: “{_snip(e.detail, 350)}”")
    if p.credential_claims:
        out.append(f"{LINE}Credentials it claims: {', '.join(p.credential_claims)}")
    if p.founded_years:
        out.append(f"{LINE}Says it has operated since: {p.founded_years[0]}")
    out.append(f"{LINE}Reviews: "
               + (f"{p.rating_count} review(s), average {p.rating:.1f}/5 [{REVIEWER}]"
                  if p.rating_count else "none on AltruList yet"))
    out.append(f"{LINE}Credibility: {rec.credibility.summary}.")
    for g in rec.credibility.gaps:
        out.append(f"{LINE}  - {g}")
    for c in rec.credibility.conflicts:
        out.append(f"{LINE}  - Conflicting information: {c}")
    if x.url:
        out.append(f"{LINE}AltruList listing: {x.url}")
    if x.website:
        out.append(f"{LINE}Website: {x.website}")
    return "\n".join(out)


def render_explain(rec: Recommendation) -> str:
    out = [(f"How {rec.listing.name} was scored (overall {round(rec.score * 100)}/100, "
            f"{rec.fit_label}):")]
    for f in rec.factors:
        if f.value is None:
            out.append(f"  - {f.name.replace('_', ' ')}: not used - {f.explanation}")
        else:
            out.append(f"  - {f.name.replace('_', ' ')} (weight {f.weight:.2f}): "
                       f"{round(f.value * 100)}/100 - {f.explanation} [{f.provenance}]")
    out.append("Missing information is left out of the score instead of counting against a "
               "provider. Whether a listing is paid or featured plays no role in ranking or "
               "credibility.")
    return "\n".join(out)


def render_categories(index: DirectoryIndex) -> str:
    have = sorted((n, c) for n, c in index.category_counts.items() if c)
    empty = sorted(n for n, c in index.category_counts.items() if not c)
    out = ["Service categories with listed providers: "
           + ", ".join(f"{n} ({c})" for n, c in have) + "."]
    if empty:
        out.append("Categories with no providers yet: " + ", ".join(empty) + ".")
    return "\n".join(out)


def render_needs(needs: Needs) -> str:
    s = needs.summary()
    rows = []
    for label, key in (("Service", "services"), ("Other topics", "keywords"),
                       ("Location", "locations"), ("Budget", "budget"),
                       ("Preferences", "preferences"), ("Organization size", "organization_size"),
                       ("Organization type", "organization_type"), ("Focus", "causes"),
                       ("Urgency", "urgency")):
        v = s[key]
        if v:
            rows.append(f"  - {label}: {', '.join(v) if isinstance(v, list) else v}")
    if not rows:
        return "I'm not remembering anything about your needs yet."
    return ("Here is what I'm remembering for this chat (kept only in memory and cleared when the "
            "chat ends or you say 'forget everything'):\n" + "\n".join(rows))
