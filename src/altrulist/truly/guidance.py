"""Code-rendered professional guidance and drafts.

These are GENERAL practice guidance and templates, never vendor facts: they name no vendor
credential, price or result. The customer's own stated needs fill the blanks. Nothing is sent.
"""

from __future__ import annotations

import re

from ..research.contacts import ContactPlan
from ..research.models import PublicContact
from .needs import Needs

GENERAL_NOTE = "This is general guidance, not a claim about any specific provider."

_TOPICS: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"feasibility stud", re.IGNORECASE), "feasibility study",
     "A feasibility (or planning) study tests whether a campaign goal is realistic before you commit. "
     "A consultant typically interviews board members, major donors and community leaders, reviews your "
     "donor records, and reports on donor readiness, a workable goal, the timeline and the leadership "
     "you would need. It's usually done before a capital campaign, so you can adjust the goal or "
     "delay rather than discover a gap midway."),
    (re.compile(r"capital campaign", re.IGNORECASE), "capital campaign basics",
     "A capital campaign is a time-limited, goal-driven effort to raise a large amount, usually for "
     "a building, endowment or major program. They usually run in phases: planning or feasibility, a "
     "quiet phase asking the largest prospects first, then a public phase. Most of the money in a "
     "campaign typically comes from a small number of large gifts, which is why board participation "
     "and a realistic donor pipeline matter more than the size of the mailing list."),
    (re.compile(r"(choose|select|hire|pick|find).{0,30}(consultant|firm|vendor|provider)|"
                r"how (do|should) (i|we) (choose|pick|hire|vet)", re.IGNORECASE), "choosing a consultant",
     "A sound selection process: write down your goal and scope first; talk to two or three firms; ask for "
     "references from organizations of similar size and cause and actually call them; ask who exactly "
     "will do the work; compare proposals on deliverables, timeline and fee structure, not just price; "
     "and check that the people you meet are the people you get."),
    (re.compile(r"(fee|fees|pay|paid|compensation|commission|percentage|contingen).{0,40}(consultant|"
                r"fundrais|campaign|raise)|(consultant|fundrais).{0,40}(fee|fees|commission|percentage|"
                r"contingen|(usually|typically|normally) (paid|charge))", re.IGNORECASE), "fee structures",
     "Fundraising consultants are commonly paid by a flat project fee, a monthly retainer or an hourly "
     "rate. Be cautious about paying a percentage of the money raised: widely followed professional "
     "ethics codes, including the Association of Fundraising Professionals' code, discourage "
     "percentage-based compensation, and it can create incentives that don't serve donors or your "
     "mission. Ask every firm to put the fee, what it covers and what is extra in writing."),
    (re.compile(r"board.{0,30}(role|involve|give|fundrais)|(role|involve).{0,20}board", re.IGNORECASE), "the board's role",
     "In most campaigns the board sets the example: members give first and at a level that is meaningful "
     "to them, open doors to prospects, and thank donors. A consultant can coach and organize, but "
     "funders notice when the board is not visibly behind the effort."),
    (re.compile(r"(grant writ|grants?).{0,30}(work|process|start|how)|how.{0,20}(write|win).{0,10}grants?", re.IGNORECASE),
     "grant seeking",
     "Grant seeking works best when you match a funder's stated priorities to a specific, costed "
     "program, read recent awards to see typical grant sizes, and build a relationship before "
     "applying. A grant writer should ask for your outcomes data and budget early."),
    (re.compile(r"(case statement|donor (retention|stewardship)|annual (fund|giving)|major gifts?)", re.IGNORECASE),
     "fundraising basics",
     "Strong fundraising programs usually combine a clear case for support, a manageable list of "
     "prospects ranked by capacity and interest, personal asks for larger gifts, and prompt, specific "
     "thanks. Retaining current donors is generally cheaper than finding new ones."),
]


def match_guidance(text: str) -> tuple[str, str] | None:
    for rx, topic, body in _TOPICS:
        if rx.search(text or ""):
            return topic, body
    return None


def guidance_body(topic: str) -> str | None:
    return next((b for _, t, b in _TOPICS if t == topic), None)


def guidance_topics() -> list[str]:
    return [t for _, t, _ in _TOPICS]


FUNDRAISING_QUESTIONS = [
    "What experience do you have with organizations of our size, cause and region, and can I speak to two of those clients?",
    "Have you run (or advised on) a campaign near our ${goal} goal? What was the goal, the timeline and the outcome, as you would describe it?",
    "Who exactly would work on our project, and how much of their time would we get?",
    "How would you decide whether our goal is realistic before we commit, for example a feasibility study?",
    "What would you need from our board and staff, and what would you expect them to do?",
    "How are you paid: a flat fee, a retainer or hourly? Do you ever work for a percentage of funds raised?",
    "What does your proposal include, what is extra, and what would the total cost likely be for a ${budget} budget?",
    "What is your proposed timeline and the first three steps in the first 30 days?",
    "What could go wrong with a project like ours, and how would you handle it?",
    "What are your credentials or professional memberships, and how can I confirm them?",
]
GENERAL_QUESTIONS = [
    "What experience do you have with nonprofits like ours, and can I contact two references?",
    "Who would do the work, and how much of their time would we get?",
    "What would the scope, deliverables, timeline and fees be, in writing?",
    "How do you measure success, and what do you need from us?",
    "How do we end the engagement if it isn't working?",
]
PROPOSAL_CHECKLIST = [
    "Scope: does it say exactly what is included, and what is not?",
    "Deliverables and dates: are there concrete outputs and a timeline you could hold them to?",
    "Fees: flat, retainer or hourly, with expenses and extras spelled out? Is any pay tied to a percentage of money raised?",
    "People: are the named people the ones who will do the work?",
    "References: did they offer two or three similar clients you can call?",
    "Evidence: does it describe comparable past work without guaranteeing results?",
    "Your obligations: what is expected from your board and staff, and is that realistic?",
    "Exit terms: how can either side end the agreement, and what happens to work already done?",
    "Conflicts: any other clients or interests that could affect their advice?",
]


def consultation_questions(needs: Needs, name: str, *, family: str | None) -> list[str]:
    goal = needs.goal.describe().replace("raise ", "") if needs.goal else "fundraising"
    budget = needs.budget.describe().replace("about ", "") if needs.budget else "your"
    base = FUNDRAISING_QUESTIONS if family == "fundraising" else GENERAL_QUESTIONS
    out = [q.replace("${goal}", goal).replace("${budget}", budget) for q in base]
    if needs.goal and needs.goal.amount_usd >= 500_000:
        out.insert(2, "At this size, would you recommend a feasibility study first, and what would it cost and "
                      "how long would it take?")
    if needs.budget and needs.goal and needs.budget.amount_usd < 0.05 * needs.goal.amount_usd:
        out.append(f"Our consulting budget is {needs.budget.describe()}: which parts of the work "
                   "could fit that budget, and what would be phased later?")
    return out[:10]


def draft_intro_email(needs: Needs, *, company: str, person: tuple[str, str, str] | None,
                      contact: ContactPlan | None, include_budget: bool = True,
                      timeline: str = "") -> tuple[str, str]:
    """(subject, body). Placeholders in [brackets] are for the customer to complete."""
    greeting = f"Dear {person[0]}," if person else f"Hello {company} team,"
    who = "[Your organization's name]"
    desc = []
    if needs.org_size:
        desc.append(f"a {needs.org_size} nonprofit")
    else:
        desc.append("a nonprofit")
    if needs.locations:
        desc.append("based in " + ", ".join(p.title() for p in needs.locations))
    org = " ".join(desc[:1]) + (" " + desc[1] if len(desc) > 1 else "")
    asks = []
    if needs.goal:
        asks.append(f"we are planning to {needs.goal.describe()}")
    svc = needs.intent_label or ", ".join(needs.services)
    if svc:
        asks.append(f"we are looking for help with {svc}")
    line1 = f"I'm writing on behalf of {who}, {org}."
    if asks:
        joined = " and ".join(asks)
        line1 += " " + joined[0].upper() + joined[1:] + "."
    else:
        line1 += " We are exploring consulting support."
    budget = (f" Our budget for consulting support is {needs.budget.describe()}, so we would "
              "appreciate understanding what is realistic within that range.") if (include_budget and needs.budget) else ""
    timeline = f" Our timeline: {timeline}." if timeline else ""
    body = (
        f"{greeting}\n\n{line1}{budget}{timeline}\n\n"
        f"We found {company} through the AltruList directory and would like to learn whether your services "
        "could be a good fit. Would you be available for a brief introductory conversation? It would help "
        "if you could tell us:\n"
        "  - what experience you have with organizations like ours,\n"
        "  - how you typically structure an engagement and your fees, and\n"
        "  - what you would need from us to give a useful estimate.\n\n"
        "Thank you for your time. I look forward to hearing from you.\n\n"
        "[Your name]\n[Your title, organization]\n[Your phone or email]")
    subject = f"Introductory inquiry from {who}" + (f": {needs.goal.describe()}" if needs.goal else "")
    return subject, body


def format_channels(channels: list[PublicContact]) -> list[str]:
    labels = {"email": "Email", "phone": "Phone", "booking": "Book a consultation", "form": "Contact page",
              "address": "Address"}
    return [f"{labels.get(c.kind, c.kind.title())}: {c.value}" for c in channels]
