# Truly: standby status and reactivation guide

**Status: STANDBY (launch postponed, not cancelled).** All Truly code, tests, configuration and documentation are
preserved in this repository (pushed to GitHub `main`). Paid features are OFF; nothing is hosted, deployed or billed.
Decision (2026-12-17): AltruList does not yet have the traffic or recurring revenue to justify hosting and AI costs.
Recurring technology spend target: **$0**.

## 1. What exists (completed functionality)
Real-AI conversation with validated tool selection (router) and grounded natural-language composition; directory search
and qualification-gated, explainable recommendations; live official-site and independent web research with citations;
compatibility assessments and comparisons (visual); public contact research (one company at a time, never guessed);
RFP interview, editor and exports (Markdown/HTML/text/PDF/Word); WordPress-login sign-in, nonprofit profiles, saved
providers/comparisons/research/RFPs/conversations (opt-in history, export, delete); verified-badge workflow (apply,
identity checks, human approval, expiry, renewal, revocation, audit); vendor application page `/verify`; admin dashboard;
WordPress connector plugin (sign-in token + signed change notices); read-only WordPress sync (webhook, 15-minute poll,
nightly reconcile); blue circular T branding with three logo concepts; budgets, lifetime spend cap, audit logs;
Docker, `render.yaml`, backup tooling. About 650 automated tests plus browser checks.

## 2. Standby configuration (what "off" means)
Local `.env` (git-ignored) is set to: `ALTRULIST_ALLOW_PAID_API_CALLS=false`, `ALTRULIST_LIVE_INTEGRATIONS=false`,
`RESEARCH_ENABLED=false`, `RESEARCH_WEB_SEARCH_ENABLED=false`. The code defaults are also off, `AnthropicBackend`
refuses to construct while the paid flag is false, the web server uses the mock AI unless started with `--ai`, and no
background scheduler runs unless started with `--scheduler`. No server process is running. Total API spend to date ≈ $0.044
of a $0.25 authorization (`python scripts/spend_report.py`; the Anthropic Console is authoritative). The API key remains in
the local `.env` only; revoke it in the Anthropic Console if you want it gone entirely (a new key takes a minute to create).

## 3. Run the local demonstration (free, no network AI)
```
.\.venv\Scripts\python -m altrulist.web --port 8765            # mock AI, cached directory snapshot
```
Open http://127.0.0.1:8765/ (widget), /truly (full page), /logos (three T concepts), /vendor-demo, /verify (vendor form),
and the admin URL with its one-time token printed in the terminal. To demo accounts locally add
`ALTRULIST_ACCOUNTS=true ALTRULIST_DEV_ACCOUNTS=true` (environment) and `data-dev-email="you@example.org"` on the widget
script tag. CLI: `python -m altrulist.truly --cache-only`. Tests: `python -m pytest`; lint: `python -m ruff check .`;
browser checks: `python scripts/browser_check.py http://127.0.0.1:8765` and `scripts/browser_check_account.py`.
Mock answers are rule-based and template-rendered; they are decent but not the real-AI experience.

## 4. Reactivation steps (in order; each needs your approval where noted)
1. **Decide the business case**: traffic and memberships justify roughly $13/month staging + $27/month production + AI usage.
2. **Re-enable AI locally first** (needs approval): in `.env` set `ALTRULIST_ALLOW_PAID_API_CALLS=true`,
   `ALTRULIST_LIVE_INTEGRATIONS=true`, a fresh key, model/prices (`claude-haiku-5-5`, $0.10/$0.50 per MTok at last check; re-verify),
   `ANTHROPIC_DAILY_USD_BUDGET`, `ANTHROPIC_LIFETIME_USD_CAP`, and for research `RESEARCH_ENABLED=true` (+
   `RESEARCH_WEB_SEARCH_ENABLED=true` only if you want paid searches, $10 per 1,000). Start with `--ai`. Re-run
   `scripts/router_live_check.py` and `scripts/anthropic_scoped_test.py` under a small cap.
3. **Staging**: follow docs/STAGING.md, docs/WORDPRESS_STAGING.md and `render.yaml`; run `python -m altrulist.preflight`;
   soak 3–7 days (docs/LAUNCH.md).
4. **Production** only after the checklist in section 7 and your written approval.

## 5. Required production credentials (names only; store in the host's secret manager)
`ANTHROPIC_API_KEY`; `WP_SSO_SECRET`, `WP_WEBHOOK_SECRET`, `ACCOUNT_TOKEN_SECRET`, `ALTRULIST_ADMIN_TOKEN` (each 32+ random
chars); `ALTRULIST_ADMIN_ALLOWED_IPS`; hosting account; WordPress admin/SFTP access for one-time plugin install on staging
then production; no Stripe or WordPress admin password is ever given to Truly.

## 6. Hosting, WordPress and costs
Hosting options and prices (read 2026-12-17; re-verify): docs/HOSTING.md. Recommended Render: staging ≈ $13/month, production
≈ $27/month before AI. Fly.io ≈ $8 / $46; Hetzner self-managed ≈ $6–8 / $14–16. AI at Haiku 5.5 is a fraction of a cent per
message; web searches cost $0.01 each plus tokens (a research-heavy answer ≈ $0.03). Cost controls: per-session call cap,
daily and monthly USD/token budgets, research per-conversation/day/month caps, lifetime cap, emergency shutdown
(docs/OPERATIONS.md). WordPress integration: wordpress-plugin/altrulist-truly/ and docs/WORDPRESS_STAGING.md (untested PHP:
no PHP runtime was available; test on staging first).

## 7. Production launch requirements (remaining)
- Staging soak and WordPress plugin test on a staging copy of altrulist.com (not yet done).
- Penetration test or independent security review; second factor for remote admin (e.g. Cloudflare Access); SSO/application
  endpoint rate limits; dependency lockfile and CI scanning (docs/SECURITY_REVIEW.md "Still open").
- Database-backed storage if more than one instance is needed (JSON files on one persistent disk today).
- Confirm UsersWP role mapping and page-cache exclusion for logged-in users.
- Legal/privacy review of the privacy notice, automated retrieval of public pages and storing public contact details.
- Owner approval of: hosting spend, recurring AI budget, free nonprofit accounts, verification policy and its wording.

## 8. Known limitations
Rule-based fallback is weaker than the AI path; independent "aggregator" sources only confirm existence; JavaScript-heavy
sites are partly extracted; chat sessions are in memory (single instance); sign-in tokens last 30 days and are not revoked on
WordPress logout; domain ownership for verification is checked only by advisory signals plus a human reviewer; mobile apps,
the project marketplace and RFP distribution are not built (design only: docs/MARKETPLACE_DATA.md).

## 9. Testing and rollback
Before any change: `pytest`, `ruff check .`, `bandit -r src -ll`, browser checks, `preflight`. Roll back a deployment by
redeploying the previous Git commit (Render keeps prior deploys); restore data with `scripts/backup.py restore` (docs/OPERATIONS.md).
Fast kill switches: admin Emergency shutdown, `ALTRULIST_EMERGENCY_SHUTDOWN=true`, set `ALTRULIST_ALLOW_PAID_API_CALLS=false`,
or remove the widget script tag / deactivate the WordPress plugin (site unaffected).
