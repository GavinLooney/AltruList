# Phase 2 discovery checklist

> Status: public discovery complete (docs/DISCOVERY.md). Remaining owner actions are in
> docs/PHASE2_ACCESS_REQUESTS.md.

Goal: learn the real architecture, read-only, before building any live connection.
Prefer a **staging copy** or **exports** over live access. Never paste secrets into chat; share them
through a password manager or put them in your local `.env` yourself.

## WordPress
- [ ] Staging site URL (or a full backup/clone). If none exists, decide whether to create one.
- [ ] Theme, directory plugin(s) (name/version), and how listings are stored (post type, custom
      fields, taxonomies for the 50+ categories). A `wp plugin list` or WP admin screenshots will do.
- [ ] Is the REST API enabled? Preferred access: a dedicated **read-only** user with an Application
      Password, created by you, on staging first.
- [ ] Export of listings (CSV/JSON): fields, counts, free vs. paid status. Anonymized is fine.
- [ ] Exact list of features that are free vs. paid today (needed before any pricing change).
- [ ] How vendors register and manage listings (forms, membership plugin, user roles).
- [ ] SEO setup (Yoast/RankMath, sitemap, permalinks) so we know what must be preserved.
- [ ] Caching/CDN/security plugins that could affect API or widget embedding.

## Stripe
- [ ] How Stripe connects to the site (plugin name/version, or custom code).
- [ ] **Test-mode** access or a test account; Dashboard screenshots of current Products/Prices
      (is $50/yr the current price? any monthly price?).
- [ ] Number of active subscribers, and whether subscriptions are tied to WordPress user IDs.
- [ ] Webhook endpoints and events currently handled; who owns them.
- [ ] Tax, coupons, trials, proration and cancellation policies in use.
- [ ] Preferred key setup: restricted, test-mode keys for development. No live secret key.

## Hosting / infrastructure
- [ ] WordPress host and plan; SSH/WP-CLI availability; staging/backup tooling.
- [ ] Where Python services should run (cloud provider, budget) and which Python versions are
      available (target 3.12/3.13).
- [ ] Scheduler preference for Letitia (cloud cron, scheduled functions, etc.).
- [ ] Domain/DNS control (needed for subdomains such as an API host) and TLS arrangements.
- [ ] Secret manager available with the chosen provider.
- [ ] Monthly budgets: Anthropic API spend cap, infrastructure cap.

## Email (no connection will be made in Phase 2)
- [ ] Provider for Chris Looney's designated business account (Google Workspace, Microsoft 365,
      other), and the sending domain.
- [ ] Approved sender name, address, and signature text (documented only).
- [ ] SPF/DKIM/DMARC status for the sending domain.
- [ ] Authorized method for future access (e.g. OAuth with least-privilege scopes vs. SMTP app
      password) and who may approve it.
- [ ] Physical mailing address and unsubscribe approach for CAN-SPAM footers.
- [ ] Policy on reply handling (replies stay in his inbox; Letitia only reads if later authorized).

## Decisions needed from the owner
- [ ] Is staging available, or should we create one?
- [ ] Who is Phase 2's point of contact for each system above?
- [ ] Confirm the Phase 2 scope remains read-only.

