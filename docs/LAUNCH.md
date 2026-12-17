# Truly launch plan (fastest responsible path)

Nothing here has been purchased, deployed or activated. Prices are approximate (late 2026) and must
be confirmed on each provider's pricing page.

## 1. Target architecture
`altrulist.com` (WordPress, unchanged) -> one `<script>` tag -> **Truly service** at
`https://truly.altrulist.com` (container: `python -m altrulist.web`) -> reads the public
GeoDirectory REST API (read-only) and receives signed change webhooks. WordPress remains the system
of record; Truly keeps only an anonymous, expiring-session copy plus a local snapshot/cache.
Truly runs on the host, not on anyone's computer, so it stays up when your PC is off.

## 2. Hosting recommendation
**Render (web service + 1 GB persistent disk)**: managed TLS, GitHub deploys, secret store,
health checks, no servers to patch. ~ $7/mo (Starter) to $25/mo (Standard, 2 GB RAM) plus ~$0.25/mo
for the disk. Alternative: Fly.io (~$4-10/mo, more manual). Domain: a `truly` CNAME in the existing DNS.
Start with Starter, one instance (sessions are in memory; scale-out needs a shared session store, a
later step).

## 3. Operating-cost estimate (per month)
| Item | Estimate |
|---|---|
| Hosting + disk | $8-26 |
| Official-site research (own fetcher) | $0 |
| Model for validated intros/extraction (Haiku 5.5, ~1-2k tokens/conversation) | ~$0.001-0.003 per conversation |
| Independent web search (optional, capped) | see docs/RESEARCH_COSTS.md: $2-$67 per 1,000-10,000 conversations (Haiku, low-moderate) |
| Monitoring/backups | $0-10 |
Typical first-month all-in: **$10-40**, with every paid AI path hard-capped by USD limits.

## 4. WordPress integration required
1. Embed (theme footer / header-footer plugin): `<script src="https://truly.altrulist.com/widget.js" data-mode="launcher" async></script>`.
2. Provider pages (GeoDirectory single-post template): add `data-listing-id="<?php echo get_the_ID(); ?>"` on a second script tag for the vendor-specific "Ask Truly".
3. Dedicated page `/truly` (a page that embeds the same script with `data-mode="page"`, or link to the service's `/truly`).
4. Change notifications: the small plugin specified in `docs/WORDPRESS_PLUGIN.md` posts HMAC-signed
   events to `/api/webhooks/wordpress` (15-min incremental + nightly reconcile cover missed events).
5. Content-Security-Policy / caching plugins must allow the script origin; exclude nothing else.
No change to registration, Stripe, subscriptions, SEO or listing data.

## 5. Credentials and permissions
`ANTHROPIC_API_KEY` (dedicated key, low monthly limit); `WP_WEBHOOK_SECRET` (random 32+ bytes);
admin token (`TRULY_ADMIN_TOKEN`, long random, admin served only on a private path/IP allow-list);
GeoDirectory read access is public (no credential). No WordPress admin password, Stripe key, or
email credential is needed. All stored in the host's secret manager, never in git.

## 6. Staging procedure
1. Approve hosting purchase. Create service `truly-staging` from `main`, `ALTRULIST_ENV=staging`.
2. Set secrets; flags: `ALTRULIST_LIVE_INTEGRATIONS=true` (read-only GETs), research official-site on,
   paid API **off**, `RESEARCH_USD_*=0`.
3. Point a staging page (password-protected) at the staging widget. Run `scripts/browser_check.py`
   against the staging URL; run `scripts/live_site_check.py` for 5 listings.
4. Run the scoped $0.25 Anthropic test (docs/ANTHROPIC_TEST_PLAN.md), then set caps for launch.
5. Soak 3-7 days with staff only; review the admin dashboard, events and cost daily.

## 7. Production procedure
1. Tag a release; deploy the same image to `truly-prod` (`ALTRULIST_ENV=production`; `.env` ignored).
2. DNS `truly.altrulist.com` -> service; verify TLS and `/healthz`.
3. Enable the plugin webhook; confirm a test edit appears within a minute.
4. Add the script tag to a single low-traffic page first (feature flag via the page), watch 24 h,
   then site-wide. Keep the emergency shutdown (admin page) and `paused` switch handy.
5. Paid AI stays capped: start with `ANTHROPIC_DAILY_USD_BUDGET=1`, `RESEARCH_USD_PER_DAY=2`.

## 8. Security requirements
HTTPS only; admin never public; secrets in secret manager; CORS limited to altrulist.com;
rate limits on (per-IP, per-session); anonymous event log only (no text/session ids); dependency
updates monthly; webhook HMAC + replay protection (built); SSRF/robots/injection protections in
research (built); log retention <= 30 days; privacy notice link in the widget menu; the owner
reviews the security findings SF-1..SF-5 in docs/SECURITY_FINDINGS.md (SF-4 blocks any Letitia work).

## 9. Backup and rollback
Persistent disk snapshots daily (provider feature) covering `data/local` (snapshot cache, research
cache, proposals, usage logs); the directory itself is rebuilt from WordPress at any time.
Rollback: redeploy the previous image tag (one click); to remove Truly from the site, delete the
script tag (the site is unaffected). Last-known-good snapshot is used if WordPress is unreachable.

## 10. Launch acceptance criteria
- 100% of automated tests and `ruff` pass; browser checks pass on desktop and mobile (Edge + one more browser).
- 20-conversation staff script (find, refine, compare, contact, RFP, research, injection attempts) has no
  invented facts; every vendor fact traceable to a listing or a cited source.
- Cost per conversation and daily cap verified against the provider invoice from the scoped test.
- Webhook + reconcile keep directory age < 1 h; stale-data notice works; emergency shutdown tested.
- Privacy review done (no PII in logs); owner sign-off on wording; rollback rehearsed on staging.
- Uptime check and alerting configured; on-call owner named.

## 11. Later milestones (designed, not built)
Accounts (WordPress SSO or magic-link) -> saved conversations, providers, comparisons, research, RFPs
(storage keyed by account id; the RFP document model is already JSON); RFP publishing and proposal
inbox (requires moderation and anti-spam design); evidence-based verified badges (built in code, off
by default, `verified_advantage` capped at 0.10); shared session store (Redis) for multi-instance;
mobile app (React Native/Expo) reusing the same API.
