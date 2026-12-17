"""Guided Request-for-Proposals builder.

Truly interviews the nonprofit step by step, pre-filling what it already knows from the
conversation (goal, service, budget, location, size, timeline), and produces an editable draft.
The draft is plain text the customer owns: it is never sent, published or shared by Truly.
Anything not provided stays a [bracketed placeholder]. Not legal advice.

Architecture note (future): the document model (`RFP.fields`) is the same structure a later
"publish project / receive proposals" feature would store per nonprofit account.
"""

from __future__ import annotations

import html
import json
import re
import secrets
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .needs import Needs

STEPS: tuple[tuple[str, str, str], ...] = (
    ("org_name", "Organization name", "What's your organization's name? (You can say “skip” to leave a placeholder.)"),
    ("background", "Organization background",
     "In a sentence or two, what does your organization do and who do you serve?"),
    ("objectives", "Project objectives", "What do you want this project to achieve?"),
    ("scope", "Scope of work", "What work do you expect the consultant to do? List the main activities."),
    ("qualifications", "Required qualifications",
     "What experience or credentials must a proposer have? (e.g. similar-size campaigns, CFRE, references)"),
    ("budget", "Budget", "What budget range is available for this engagement? (Say “not disclosed” if you prefer.)"),
    ("timeline", "Timeline", "What's the target timeline, including when the work should start and finish?"),
    ("deliverables", "Deliverables", "What specific deliverables do you expect (reports, plans, trainings…)?"),
    ("submission", "Submission requirements",
     "What should proposals include, and by what date and how should they be sent to you?"),
    ("evaluation", "Evaluation criteria",
     "How will you judge proposals? Say “use the default” for a standard weighted set."),
)
KEYS = [k for k, _, _ in STEPS]
LABEL = {k: lbl for k, lbl, _ in STEPS}
DEFAULT_EVAL = ("Relevant experience with organizations like ours (30%); Approach and understanding of our "
                "goals (25%); Team qualifications and references (20%); Cost and value (15%); "
                "Timeline and availability (10%)")
_CANCEL = re.compile(r"^\s*(cancel|stop|never ?mind|exit|quit|abort)\b", re.IGNORECASE)
_SKIP = re.compile(r"^\s*(skip|pass|later|not sure|n/?a|unknown)\b", re.IGNORECASE)
_BACK = re.compile(r"^\s*(back|previous|go back)\b", re.IGNORECASE)
_SHOW = re.compile(r"^\s*(show|preview|display|view)\b|\b(show|see) (me )?(the )?(rfp|draft|document)\b", re.IGNORECASE)
_DONE = re.compile(r"^\s*(done|finish(ed)?|that'?s all|complete|looks good|generate)\b", re.IGNORECASE)
_EDIT = re.compile(r"^\s*(?:change|edit|update|set|revise|replace)\s+(?:the\s+)?([a-z ]{3,30}?)\s*(?:to|:|=|as)\s*(.+)$",
                   re.IGNORECASE | re.DOTALL)
START = re.compile(r"\b(?:rfp|request for proposals?|request-for-proposals?|write (?:a |an )?(?:proposal request|"
                   r"project brief)|put out (?:a )?(?:bid|request)|solicit proposals)\b", re.IGNORECASE)


@dataclass
class RFP:
    fields: dict[str, str] = field(default_factory=dict)
    skipped: set[str] = field(default_factory=set)
    step: int = 0
    active: bool = False
    title: str = ""
    token: str = ""


def prefill(needs: Needs, timeline: str = "") -> tuple[dict[str, str], str]:
    """What the conversation already tells us. Returns (fields, project title)."""
    f: dict[str, str] = {}
    service = needs.intent_label or (needs.services[0] if needs.services else "")
    title = f"{service} services" if service else "Professional services"
    if needs.goal and needs.goal.amount_usd:
        f["objectives"] = f"{needs.goal.describe().capitalize()} for our organization."
    elif needs.goal:
        f["objectives"] = f"{needs.goal.describe().capitalize()}."
    if service:
        f["scope"] = f"Provide {service.lower()} services for our organization (details to be refined)."
    if needs.budget and needs.budget.kind == "amount":
        f["budget"] = needs.budget.describe().replace("about", "Approximately") + " for this engagement."
    if timeline:
        f["timeline"] = timeline
    who = " ".join(x for x in (needs.org_size, needs.org_type) if x)
    where = (" based in or serving " + ", ".join(p.title() for p in needs.locations)) if needs.locations else ""
    if who or where:
        f["background"] = f"We are a {who or 'nonprofit'}".rstrip() + (" nonprofit organization" if who and
                          "nonprofit" not in who else "") + where + "."
    return f, title


def start(needs: Needs, timeline: str = "") -> RFP:
    f, title = prefill(needs, timeline)
    r = RFP(fields=f, title=title, active=True, token=secrets.token_urlsafe(12))
    _advance(r)
    return r


def _advance(r: RFP) -> None:
    while r.step < len(STEPS) and (KEYS[r.step] in r.fields or KEYS[r.step] in r.skipped):
        r.step += 1


def current_question(r: RFP) -> str:
    if r.step >= len(STEPS):
        return ""
    q = STEPS[r.step][2]
    pre = [f"{LABEL[x]}: {v}" for x, v in r.fields.items()][:6]
    head = ("From our conversation I've already filled in: " + "; ".join(pre) + ".\n\n") if pre and r.step <= 1 \
        else ""
    return f"{head}({r.step + 1} of {len(STEPS)}) {q}"


def document(r: RFP, today: date | None = None) -> tuple[str, str, str, list[tuple[str, str]]]:
    """(title, organization, date, [(heading, text)]) with [placeholders] for anything not answered."""
    d = (today or date.today()).strftime("%B %d, %Y")

    def val(k: str) -> str:
        v = r.fields.get(k, "").strip()
        if k == "evaluation" and v.lower().startswith(("use the default", "default")):
            v = DEFAULT_EVAL
        return v or f"[{LABEL[k]} - to be completed]"
    org = r.fields.get("org_name") or "[Organization name]"
    sections = [
        ("Organization Background", val("background")),
        ("Project Objectives", val("objectives")),
        ("Scope of Work", val("scope")),
        ("Required Qualifications", val("qualifications")),
        ("Budget", val("budget")),
        ("Timeline", val("timeline")),
        ("Deliverables", val("deliverables")),
        ("Proposal Submission Requirements", val("submission")),
        ("Evaluation Criteria", val("evaluation")),
    ]
    return f"Request for Proposals: {r.title}", org, d, sections


FOOTER = ("Draft prepared with Truly on AltruList. Review and edit before use; this is not legal advice "
          "and has not been sent to anyone.")


def render_binary(r: RFP, fmt: str, today: date | None = None) -> bytes:
    from . import exports
    title, org, d, sections = document(r, today)
    doc = (title, sections, [f"Issued by: {org}", f"Date: {d}", "", FOOTER])
    return exports.make_pdf(doc) if fmt == "pdf" else exports.make_docx(doc)


def record(r: RFP, account_id: str = "") -> dict[str, object]:
    """Stable, versioned storage record. A future project marketplace would publish FROM this record;
    nothing here is published, distributed or sent to any vendor (status is always 'draft')."""
    return {"schema": 1, "status": "draft", "account_id": account_id, "title": r.title,
            "fields": dict(r.fields), "skipped": sorted(r.skipped), "published": False,
            "distributed_to": []}


def render(r: RFP, fmt: str = "md", today: date | None = None) -> str:
    title, org, d, sections = document(r, today)
    if fmt == "html":
        body = "".join(f"<h2>{html.escape(h)}</h2><p>{html.escape(t).replace(chr(10), '<br>')}</p>"
                       for h, t in sections)
        return (f"<!doctype html><meta charset=utf-8><title>{html.escape(title)}</title>"
                f"<body style='font-family:Georgia,serif;max-width:46em;margin:2em auto;line-height:1.5'>"
                f"<h1>{html.escape(title)}</h1><p><b>Issued by:</b> {html.escape(org)}<br><b>Date:</b> {d}</p>"
                f"{body}<hr><p><small>Draft prepared with Truly on AltruList. Review and edit before use; "
                f"this is not legal advice and has not been sent to anyone.</small></p></body>")
    if fmt == "txt":
        out = [title.upper(), f"Issued by: {org}", f"Date: {d}", ""]
        for h, t in sections:
            out += [h.upper(), t, ""]
        out.append("Draft prepared with Truly on AltruList. Review before use; not legal advice; not sent to anyone.")
        return "\n".join(out)
    out = [f"# {title}", f"**Issued by:** {org}  ", f"**Date:** {d}", ""]
    for h, t in sections:
        out += [f"## {h}", t, ""]
    out.append("---\n*Draft prepared with Truly on AltruList. Review and edit before use; this is not legal "
               "advice and has not been sent to anyone.*")
    return "\n".join(out)


def _field_for(name: str) -> str | None:
    n = name.lower().strip()
    for k, lbl, _ in STEPS:
        if n in (k, lbl.lower(), k.replace("_", " ")) or n.rstrip("s") == lbl.lower().rstrip("s"):
            return k
    for k, lbl, _ in STEPS:
        if n and (n in lbl.lower() or lbl.lower().split()[0] == n.split()[0]):
            return k
    return None


@dataclass
class Turn:
    text: str
    done: bool = False
    cancelled: bool = False


def turn(r: RFP, message: str) -> Turn:
    """Process one customer message while the RFP interview is active."""
    msg = message.strip()
    if _CANCEL.match(msg):
        r.active = False
        return Turn("Okay, I've stopped the RFP. Your draft is still available if you say “show my RFP”.",
                    cancelled=True)
    m = _EDIT.match(msg)
    if m and (k := _field_for(m.group(1))):
        r.fields[k] = m.group(2).strip()[:1500]
        r.skipped.discard(k)
        return Turn(f"Updated {LABEL[k].lower()}.\n\n" + (current_question(r) or "Say “show” to preview or "
                    "“done” to finish."))
    if _SHOW.search(msg):
        return Turn(render(r, "txt") + "\n\n" + (current_question(r) or "Say “done” to finish."))
    if _DONE.match(msg) or r.step >= len(STEPS):
        r.active = False
        return Turn("Here is your draft RFP. You can edit it any time (“change the budget to …”), and download "
                    "it below. I haven't sent it to anyone.\n\n" + render(r, "txt"), done=True)
    if _BACK.match(msg):
        r.step = max(0, r.step - 1)
        r.fields.pop(KEYS[r.step], None)
        r.skipped.discard(KEYS[r.step])
        return Turn(current_question(r))
    k = KEYS[r.step]
    if _SKIP.match(msg):
        r.skipped.add(k)
    else:
        r.fields[k] = msg[:1500]
    r.step += 1
    _advance(r)
    if r.step >= len(STEPS):
        r.active = False
        return Turn("That's everything. Here is your draft RFP; edit it any time (“change the timeline to …”) "
                    "and download it below. I haven't sent it to anyone.\n\n" + render(r, "txt"), done=True)
    return Turn(current_question(r))


class RFPStore:
    """Optional local storage of drafts by random token (prepares per-account saving later)."""

    def __init__(self, directory: str | Path | None) -> None:
        self.dir = Path(directory) if directory else None

    def save(self, r: RFP) -> str:
        if not self.dir:
            return ""
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / f"{r.token}.json").write_text(json.dumps({"fields": r.fields, "title": r.title}),
                                                  encoding="utf-8")
        return r.token

    def load(self, token: str) -> RFP | None:
        if not self.dir or not re.fullmatch(r"[A-Za-z0-9_-]{8,40}", token):
            return None
        p = self.dir / f"{token}.json"
        if not p.exists():
            return None
        d = json.loads(p.read_text(encoding="utf-8"))
        return RFP(fields=d.get("fields", {}), title=d.get("title", ""), token=token)
