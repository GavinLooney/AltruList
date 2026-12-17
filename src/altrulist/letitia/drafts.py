"""Unsent draft generation: vendor invitations, nonprofit outreach, member-engagement messages.

NOTHING here sends anything. Drafts are text for the owner (Chris Looney) to review, edit and send
himself from his own account. Rules enforced in code:
 * personalization uses only facts recorded on the prospect with a public source URL;
 * credibility statements come only from ``CREDIBILITY`` (each fact has a source and a verification note);
 * program terms are pending approval, so every draft is stamped and cannot be marked ready while
   unresolved ``{{PLACEHOLDERS}}`` (terms approval, postal address, unsubscribe wording) remain.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from altrulist.letitia.funnel import P, ProspectDB


# Verified 2026-12-17 from public pages (see docs/FOUNDING_MEMBER_PROGRAM.md). Wording is the
# sources' own; re-check before use. Chris must confirm every item himself. Not verified, so NOT
# included: certifications (e.g. CFRE), awards, speaking engagements, campaign dollar totals.
def _load_credibility() -> tuple[dict[str, str], ...]:
    """Verified public facts about the owner (data file so it is reviewable without code changes)."""
    path = Path(__file__).with_name("credibility.json")
    return tuple(json.loads(path.read_text(encoding="utf-8")))


# Verified 2026-12-17 from public pages (see docs/FOUNDING_MEMBER_PROGRAM.md); each fact has a source
# and a verification note. NOT verified, so excluded: certifications (e.g. CFRE), awards, speaking
# engagements, campaign dollar totals. The owner must confirm every item before use.
CREDIBILITY = _load_credibility()

PLACEHOLDER = re.compile(r"\{\{[A-Z_]+\}\}")
FOOTER = ("\n\n--\n{{SENDER_SIGNATURE}}\n{{POSTAL_ADDRESS}}\n{{UNSUBSCRIBE_LINE}}")
BANNER = "DRAFT - NOT SENT - program terms pending owner approval; owner must review before any use."


@dataclass
class Draft:
    kind: str
    subject: str
    body: str
    prospect_id: int | None = None
    facts_used: list[dict[str, str]] = field(default_factory=list)
    banner: str = BANNER

    @property
    def unresolved(self) -> list[str]:
        return sorted(set(PLACEHOLDER.findall(self.subject + self.body)))

    @property
    def ready_for_owner_review(self) -> bool:
        return True  # reviewing is always allowed; sending never is (see ready_to_send)

    @property
    def ready_to_send(self) -> bool:
        return not self.unresolved


def credibility(ids: tuple[str, ...] = ("fulcrum", "firm_role", "books")) -> list[dict[str, str]]:
    return [c for c in CREDIBILITY if c["id"] in ids]


def _need_facts(db: ProspectDB, p: P, minimum: int = 1) -> list[dict[str, str]]:
    facts = [f for f in db.facts(p.id) if f["fact"] and f["source"].startswith("http")]
    if len(facts) < minimum:
        raise ValueError("Add at least one sourced fact about this prospect (add_source with a fact) "
                         "before drafting; generic invitations are not produced.")
    return facts


def vendor_invitation(db: ProspectDB, pid: int) -> Draft:
    p = db.get(pid)
    if p.ptype != "vendor":
        raise ValueError("Not a vendor prospect.")
    facts = _need_facts(db, p)
    creds = credibility(("fulcrum", "books"))
    why = " ".join(f"{f['fact'].rstrip('.')} ({f['source']})." for f in facts[:2])
    body = (
        f"Hello {{{{CONTACT_NAME}}}},\n\n"
        f"I'm reaching out personally because of your work at {p.organization}: {why} "
        f"That is the kind of nonprofit-focused expertise nonprofit leaders look for"
        f"{' in ' + p.category if p.category else ''}.\n\n"
        f"I'm {creds[0]['claim'].replace('Founder and CEO of', 'the founder of')} and the author "
        f"of The Five Tool Fundraiser. I'm building AltruList (https://altrulist.com), a national "
        f"directory where nonprofits find trusted service providers.\n\n"
        f"{{{{FOUNDING_OFFER_TERMS}}}}\n\n"
        f"To join, create an account and submit your listing: {{{{REGISTRATION_LINK}}}}. "
        f"If you would rather not hear from me, reply and I will not contact you again."
    )
    return Draft("vendor_invitation", f"An invitation to list {p.organization} on AltruList",
                 body + FOOTER, p.id, facts[:2] + creds[:2])


def nonprofit_outreach(db: ProspectDB, pid: int) -> Draft:
    p = db.get(pid)
    if p.ptype != "nonprofit":
        raise ValueError("Not a nonprofit prospect.")
    facts = _need_facts(db, p)
    body = (
        f"Hello {{{{CONTACT_NAME}}}},\n\n"
        f"I noticed {facts[0]['fact'].rstrip('.')} ({facts[0]['source']}). "
        f"AltruList (https://altrulist.com) is a free national directory of vetted service "
        f"providers for nonprofits - fundraising, strategy, marketing, training and more. "
        f"There is no cost to search or to create an account{{{{NONPROFIT_ACCOUNT_NOTE}}}}.\n\n"
        f"If it is useful, please share it with colleagues or peer organizations, and tell me "
        f"which services you struggle to find - that guides which providers I invite next.\n\n"
        f"If you would rather not hear from me, reply and I will not contact you again."
    )
    return Draft("nonprofit_outreach", "A free directory of nonprofit service providers",
                 body + FOOTER, p.id, facts[:1])


ENGAGEMENT: dict[str, tuple[str, str]] = {
    "welcome": ("Welcome to AltruList, {{MEMBER_NAME}}",
                "Thank you for joining as a founding member. {{FOUNDING_OFFER_TERMS}} "
                "Your next step is completing your listing: {{LISTING_LINK}}."),
    "profile_completion": ("Finishing your AltruList listing",
                           "Your listing is {{COMPLETION_PERCENT}}% complete. Missing: {{MISSING_FIELDS}}. "
                           "Complete profiles are easier for nonprofits to evaluate."),
    "profile_improvement": ("Ideas to strengthen your listing",
                            "Suggestions based on your current listing: {{SUGGESTIONS}} "
                            "(only changes you approve are made)."),
    "new_features": ("What's new on AltruList", "{{FEATURE_SUMMARY}}"),
    "feedback_request": ("How is AltruList working for you?",
                         "We would value 2 minutes of feedback: {{FEEDBACK_LINK}}. Replies are read by a person."),
    "referral_request": ("Know another nonprofit service provider?",
                         "If a colleague would be a fit, feel free to share: {{REGISTRATION_LINK}}."),
    "membership_value": ("Your first months on AltruList",
                         "Summary of what your listing has done so far: {{VERIFIED_STATS}} "
                         "(only real, recorded numbers; none shown if unavailable)."),
    "trial_expiry_notice": ("Your founding membership ends on {{TRIAL_END_DATE}}",
                            "Your complimentary membership ends on {{TRIAL_END_DATE}}. Nothing will be charged "
                            "unless you choose to continue. Options: {{CONTINUATION_OPTIONS}}."),
    "paid_conversion_invitation": ("Continue your AltruList membership?",
                                   "If you would like to keep your listing active: $5/month or $50/year "
                                   "{{PRICING_CONFIRMATION}}. You will only be charged after you authorize "
                                   "it yourself: {{CHECKOUT_LINK}}."),
}


def engagement_draft(kind: str) -> Draft:
    if kind not in ENGAGEMENT:
        raise ValueError(f"Unknown engagement kind {kind!r}; choose from {sorted(ENGAGEMENT)}")
    subj, body = ENGAGEMENT[kind]
    return Draft(kind, subj, f"Hello {{{{MEMBER_NAME}}}},\n\n{body}{FOOTER}")
