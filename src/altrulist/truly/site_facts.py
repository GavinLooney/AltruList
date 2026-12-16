"""Verified facts about using AltruList. Truly answers site questions ONLY from this list.

Every fact was read from a public altrulist.com page and quotes its source. Re-verify before
changing: pages can change, and the owner may correct them (see PRICE note below).
No fact here says anything about a monthly plan: none is published, so Truly must not either.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

BASE = "https://altrulist.com"
VERIFIED_ON = "2026-12-16"


@dataclass(frozen=True)
class SiteFact:
    id: str
    keywords: tuple[str, ...]  # lower-case phrases; any hit scores
    answer: str
    source_url: str
    source_quote: str  # exact public wording the answer relies on
    needs_owner_confirmation: bool = False


FACTS: tuple[SiteFact, ...] = (
    SiteFact(
        "find_providers",
        ("how do i search", "how does altrulist work", "how do i use", "how to use",
         "how do i find a provider", "how does it work", "search the directory", "browse"),
        "You can search AltruList for free. Use the search on the Find Your Expert page, or browse "
        "the service categories, then open a provider's profile to review its services and service "
        "areas and contact the provider directly.",
        f"{BASE}/find-your-expert/",
        "Use AltruList for free to find service providers for your nonprofit. Open a profile to "
        "review services and service areas, then contact the provider directly to discuss your "
        "project.",
    ),
    SiteFact(
        "free_for_nonprofits",
        ("is it free", "free for nonprofits", "cost to search", "do nonprofits pay",
         "does it cost nonprofits", "charge nonprofits", "pay to search"),
        "Searching AltruList is free for nonprofits.",
        f"{BASE}/join-our-pro-network/",
        "Searching AltruList is free for nonprofits.",
    ),
    SiteFact(
        "get_listed",
        ("get listed", "list my business", "list my company", "join the network", "join altrulist",
         "add my business", "add a listing", "add my listing", "sign up as a provider",
         "become a provider", "register my", "how do i register", "how to register",
         "create a listing", "submit a listing", "create account", "create an account",
         "i'm a vendor", "i am a vendor", "i'm a provider", "i am a provider", "who can be listed",
         "who can get listed", "can i list"),
        "Providers join from the Join Our Pro Network page: create an account, then submit your "
        "listing for review. AltruList is for businesses and independent professionals who provide "
        "services to nonprofits. You have to be logged in to add a listing.",
        f"{BASE}/join-our-pro-network/",
        "Create an account to get started, then submit your listing for review. / AltruList is for "
        "businesses and independent professionals who provide services to nonprofits. / You must "
        "login to post.",
    ),
    SiteFact(
        "provider_price",
        ("how much", "price", "pricing", "fee", "cost to list", "listing cost", "subscription",
         "subscribe", "annual", "per year", "yearly", "what does it cost", "how much is a listing",
         "cost of a listing", "cost to join", "membership"),
        "The Join Our Pro Network page states that new provider listings cost $49 per year. "
        "Searching is free for nonprofits.",
        f"{BASE}/join-our-pro-network/",
        "New provider listings cost $49 per year.",
        needs_owner_confirmation=True,  # the project brief says $50; confirm before relying on it
    ),
    SiteFact(
        "when_charged",
        ("when am i charged", "when do i pay", "charged", "billing", "pay after", "payment",
         "when is payment"),
        "According to the Join Our Pro Network page, you are charged only after your listing is "
        "approved.",
        f"{BASE}/join-our-pro-network/",
        "You’ll be charged only after your listing is approved.",
    ),
    SiteFact(
        "monthly_plan",
        ("monthly", "per month", "month to month", "monthly plan", "pay monthly"),
        "The Join Our Pro Network page only describes a per-year listing fee. I don't have verified "
        "information about any monthly option, so I can't say one exists. The Contact Us page is "
        "the place to ask.",
        f"{BASE}/join-our-pro-network/",
        "New provider listings cost $49 per year.",
        needs_owner_confirmation=True,
    ),
    SiteFact(
        "login_account",
        ("log in", "login", "sign in", "forgot password", "forgot my password", "password",
         "lost my password", "reset my password", "reset password", "my account",
         "can't log in", "cannot log in", "lost password", "username"),
        "Use the Login page to sign in with your username or email and password. It also has "
        "'Create account' and 'Forgot password?' links.",
        f"{BASE}/login/",
        "Username or Email / Password / Remember Me / Login / Create account / Forgot password?",
    ),
    SiteFact(
        "contact",
        ("contact", "support", "talk to a human", "speak to someone", "customer service",
         "reach you", "email you", "phone number for altrulist", "get in touch"),
        "For anything I can't answer, please use the Contact Us page.",
        f"{BASE}/contact-us/",
        "Contact Us",
    ),
    SiteFact(
        "ownership",
        ("who owns", "who runs", "who is behind", "five tool", "subsidiary", "owned by",
         "who created altrulist", "about altrulist", "what is altrulist"),
        "AltruList is a searchable directory of experts serving nonprofits. The site states that "
        "AltruList is a wholly owned subsidiary of The Five Tool Fundraiser, Inc.",
        f"{BASE}/about/",
        "AltruList is a wholly owned subsidiary of The Five Tool Fundraiser, Inc.",
    ),
    SiteFact(
        "disclaimer",
        ("responsible", "liable", "liability", "endorse", "endorsement", "vetted", "background check",
         "verify the providers", "are providers verified", "are they verified", "trust the",
         "outcomes", "risk"),
        "The site's footer states that AltruList and The Five Tool Fundraiser, Inc. are not "
        "responsible for any outcomes resulting from information provided on the website, and that "
        "the user assumes all risk. I don't have verified information that AltruList independently "
        "vets providers, so please check references yourself.",
        f"{BASE}/",
        "AltruList and The Five Tool Fundraiser, Inc. are not responsible for any outcomes "
        "resulting from information provided on this website. The user assumes all risk.",
    ),
)

CATEGORIES_TOPIC = ("what categories", "what services", "which services", "types of providers",
                    "what kind of providers", "what do you list", "what's listed", "what is listed",
                    "list of categories", "categories do you")


@dataclass(frozen=True)
class FactMatch:
    fact: SiteFact
    score: int


def match_fact(text: str) -> FactMatch | None:
    """Best keyword match, or None. Longer phrases score higher; ties prefer the first fact."""
    t = " " + re.sub(r"[^a-z0-9' ]+", " ", text.lower()) + " "
    t = re.sub(r"\s+", " ", t)
    best: FactMatch | None = None
    for f in FACTS:
        score = sum(len(k.split()) * 2 - 1 for k in f.keywords if f" {k} " in t)
        if score and (best is None or score > best.score):
            best = FactMatch(f, score)
    return best


def asks_for_categories(text: str) -> bool:
    t = text.lower()
    return any(k in t for k in CATEGORIES_TOPIC)
