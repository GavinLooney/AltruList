# AltruList — Project Instructions

AltruList (https://altrulist.com) is a national directory connecting nonprofits with service
providers (50+ categories). Project owner: Gavin Looney. We are **expanding an existing WordPress
site**, not rebuilding it. Repo: gavinlooney/altrulist.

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

## Permanent rules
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
