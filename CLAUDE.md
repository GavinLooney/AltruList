# AltruList — Project Instructions

AltruList (https://altrulist.com) is a national directory connecting nonprofits with service
providers (50+ categories). Project owner: Gavin Looney. We are **expanding an existing WordPress
site**, not rebuilding it. Repo: gavinlooney/altrulist.

## Vision (permanent)
AltruList is a **marketplace**, not a simple directory. Its advantage is intelligent, personalized,
trustworthy recommendations. Four components: **AltruList** (the marketplace), **Truly** (AI
concierge), **Letitia** (autonomous business-development and vendor-research agent), and the
**management dashboard**. Principles: understand the user's primary service intent and keep it
across refinements; a fundraising goal is not a consulting budget; service compatibility is a gate
and generic words never rank; never pad results with unrelated vendors; never assume budget fit
without published pricing; keep facts, vendor claims and customer opinions distinct; reviews are
unverified opinion unless verified; no reviews is never a penalty; keep data continuously in sync
(webhook / 15-min incremental / nightly reconcile) with last-known-good fallback and an audit trail;
private registration/payment events never reach public chat; model spend counts input, output,
retries and failed requests.

## CURRENT STRATEGIC PRIORITIES (2026-12-17; override the workstream order below)
Truly's public launch is POSTPONED (not cancelled) until traffic and revenue justify hosting and AI costs. Truly is in
STANDBY: paid APIs, paid web search, live integrations and background processes are OFF by default; reactivation is documented
in docs/TRULY_REACTIVATION.md. Immediate priorities: (1) vendor recruitment, (2) directory expansion, (3) nonprofit customer
acquisition, (4) website traffic growth, (5) SEO improvement, (6) vendor membership conversion, (7) revenue generation,
(8) low-cost vendor verification. Target additional recurring technology expense: $0; any recurring expense needs separate
approval. Letitia is the next development priority, local and human-supervised first (docs/LETITIA_PLAN.md); sending email,
contacting prospects, purchasing services or enabling paid APIs still requires explicit authorization. Retain: project
marketplace, AI-powered RFP distribution, personalized accounts, mobile apps, annual AltruList Excellence Awards.

## Founding Member acquisition (2026-12-17; proposal, owner approval required)
Letitia's primary metric is **registrations and completed vendor listings**, not outreach volume. Proposed
Founding Member offer (6 months complimentary, no card, no auto-charge, then $5/mo or $50/yr) is documented in
docs/FOUNDING_MEMBER_PROGRAM.md and must be approved before any production change or external message.
Credibility statements about Christopher Looney may only use facts in `letitia/credibility.json` (each sourced);
never invent credentials. Funnel/reports: `python -m altrulist.letitia`. Drafts are unsent and need his approval.

## Workstreams
1. Subscriptions: add $5/month; keep $50/year with $60 crossed out, savings $10 (~17%). Stripe.
2. Truly AI: concierge grounded ONLY in verified directory listings (Python + Anthropic API).
3. Letitia AI: internal prospecting/outreach assistant (vendors + nonprofits); all outbound
   messaging disabled until authorized. See "Letitia — permanent requirements".
4. Admin dashboard: usage, pipeline, revenue, costs, health, logs, agent on/off controls.
5. Mobile app (iOS/Android): evaluate React Native + Expo.

## Letitia — permanent requirements
- Letitia is an INTERNAL AI business development assistant, not a public-facing email identity.
- Her scope covers BOTH vendor acquisition (service providers to list) and nonprofit customer
  acquisition (nonprofits who would use the directory). Prospects are typed `vendor` / `nonprofit`.
- All authorized outbound communication is sent through Chris Looney's designated business email
  account, using his approved sender name, email address, and signature. Replies return to his
  designated business inbox. Sender identity comes from `OUTREACH_SENDER_*` settings; sending is
  blocked if any is missing.
- Research and personalize without inventing relationships, facts, or prior interactions. Every
  personalization fact must trace to a recorded public source (`Prospect.sources`).
- Required controls: human approval, unsubscribe management, suppression lists, duplicate
  prevention, daily sending limits, emergency shutdown.
- Do NOT connect to the email account or send any message until the owner explicitly authorizes it.

## Truly — permanent requirements (intelligent matching, not keyword search)
- Keep the directory in sync with WordPress (system of record): incremental diff of new, updated,
  approved, inactive and removed vendors; scheduled sync, manual refresh, sync logs, safe fallback
  to cache when the API is down (guard against suspicious mass removals).
- Build a structured vendor intelligence profile from existing verified fields (services,
  specialties, nonprofit experience, geography, credentials, reviews, ratings, pricing info,
  verification status). Identify, but never assume, extra fields that would help.
- Matching is explainable and configurable (service relevance, nonprofit experience, reputation,
  geography, budget, org needs); missing-data factors are excluded, not guessed.
- Credibility is a separate evidence-based assessment. Paid/featured listing status is never
  ingested or used; vendor claims never raise credibility.
- Handle missing, outdated, unverified and conflicting info openly. Never invent credentials,
  reviews, ratings, pricing or qualifications. Recommendations explain fit, list limitations, and
  distinguish verified facts from vendor claims.
- Feedback and analytics are structured, anonymous and privacy-conscious (no session ids/text).
- Unmet demand and coverage gaps feed Letitia's recruitment priorities.
- Dashboard shows sync health, vendor verification, matching performance, recommendation quality.
- Real Anthropic calls stay disabled until authorized; budgets default to 0.

## Letitia — third permanent responsibility: vendor intelligence and data quality
- Eventually research existing AltruList vendors: find outdated profiles; discover documented
  credentials, nonprofit experience, specialties, geographic coverage, pricing information and
  independent reputation evidence.
- Every finding records source, date, provenance and verification status. Suggested profile
  updates require human approval. Never fabricate; never automatically overwrite WordPress
  listings (WordPress stays the system of record).
- Truly will eventually incorporate approved vendor intelligence into matching and credibility.
- NOT implemented yet: the research engine is scheduled (see ROADMAP.md).

- Preserve the existing WordPress site, vendor data, SEO, registrations, and payments.
- NEVER modify production without explicit authorization.
- NEVER expose credentials in code, logs, GitHub, or chat. Use env vars / secret manager.
- Keep dev, staging, and production separate (`ALTRULIST_ENV`).
- Modular architecture; document decisions (docs/DECISIONS.md) and open questions (docs/ASSUMPTIONS.md).
- Minimize API/infrastructure cost. No unnecessary parallel agents or expensive research.
- Use mocked integrations during initial development.
- Explicit user authorization required before: sending email, initiating payments, deploying,
  or making paid application API calls.
- Do not bypass security permissions.
- Do not assume WordPress/Stripe architecture; verify before writing live connections.
- Keep automated tests and version control. Do not push to GitHub until the owner has reviewed.
- Work phase by phase; stop at the end of the assigned phase.

## Code layout
`src/altrulist/{common,directory,truly,letitia,wordpress,stripe_integration,admin}`; tests in `tests/`.
`directory` = privacy-minimal snapshot/cache/search; `wordpress.geodir` = read-only public API client.
Never add email, phone, contact-person, author/user ids or LinkedIn to directory models or caches.
Truly vendor facts must be rendered from the snapshot by code, never by the model (see docs/DECISIONS.md #13).
All live/paid/outbound actions must go through `altrulist.common.safety` gates (fail closed;
emergency shutdown overrides everything). Secrets must never appear in `repr()`.

Settings load from the real environment layered over a local `.env` (environment wins); `.env` is
ignored when `ALTRULIST_ENV=production`. Production secrets come from the secret manager.

## Commands (Windows; Python via `py` launcher)
- Setup: `py -m venv .venv; .\.venv\Scripts\python -m pip install -e ".[dev]"`
- Test: `.\.venv\Scripts\python -m pytest`
- Truly demo: `.\.venv\Scripts\python -m altrulist.truly` (mock AI; add `--cache-only` to avoid network)
- Lint: `.\.venv\Scripts\python -m ruff check .`

## Conversation and research — permanent requirements
- Follow-up messages about a company are answered about that company; never restart the search. Keep
  goal/budget/location/timeline/decision-stage context; clarify only when truly ambiguous.
- Research is off by default, fails closed, and is bounded by budgets (USD caps default 0). Do not claim
  live internet access or live WordPress sync until authorized, activated and tested.
- Contacts only from retrieved official pages; never guess emails/phones; refuse bulk harvesting;
  Truly never contacts anyone. External providers are labelled non-members. Retrieved web text is
  untrusted; vendor facts are code-rendered with source links; research never edits WordPress
  (human-approved proposals only). No outreach by Letitia. See docs/RESEARCH.md.
