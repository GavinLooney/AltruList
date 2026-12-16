# Security findings for future remediation

Source: read-only public inspection on 2026-12-16 (see DISCOVERY.md). **None of these has been
fixed or tested beyond what is stated.** They concern the production WordPress site, which this
project must not modify without explicit authorization. All fixes are owner/admin actions; UI
paths below are best-effort hints to be verified on **staging first**.

| ID | Finding | Severity (my estimate) | Status |
|---|---|---|---|
| SF-1 | Vendor emails are bulk-readable via the public REST API | Medium (privacy / spam) | Open |
| SF-2 | WordPress user enumeration via `/wp-json/wp/v2/users` | Medium | Open |
| SF-3 | MCP-related REST routes registered; authentication unverified | Unknown until checked | Open, needs admin |
| SF-4 | Custom Stripe webhook route; signature verification unverified | High if unverified | Open, needs code review |
| SF-5 | GeoDirectory write routes exposed (auth assumed, untested) | Low (expected to require auth) | Open, needs admin |

## SF-1  Public vendor email exposure
- **Evidence:** `GET /wp-json/geodir/v2/listings` returns the `email` field for all 47 listings,
  unauthenticated (plus phone, contact name, LinkedIn). The same email also appears as a
  `mailto:` link on the public listing page (checked on one listing), so *display* may be
  intentional; the issue is that the API makes **bulk harvesting** trivial.
- **Risk:** spam/phishing against vendors; vendors may not expect a machine-readable list.
- **Remediation options (owner decides):**
  1. Remove/hide the field in the API with a small plugin filter on the GeoDirectory REST response
     (cleanest; needs a developer; test on staging).
  2. Mark the email custom field as not publicly visible, if GeoDirectory offers that for the
     field (check Custom Fields settings), and use the "Contact Provider" form instead of a
     `mailto:` link.
  3. Add a Cloudflare rate-limit/WAF rule for `/wp-json/geodir/v2/listings`.
  4. Obscure addresses on pages (contact form only).
- **Our side (already done):** Truly's client never requests or stores email, phone, contact
  name, LinkedIn or author fields, and scrubs emails/phones from descriptions (tests in
  `tests/test_privacy.py`). Note: fixing this server-side must not remove title, content,
  categories, location, service area, website or link, which Truly needs.
- **Verify fix:** re-run `GET .../listings?_fields=id,email` and confirm no email values.

## SF-2  WordPress user enumeration
- **Evidence:** `GET /wp-json/wp/v2/users` returns 49 users (display name, slug, profile URL,
  avatar hash) without authentication. Usernames are the first half of a brute-force attack.
- **Remediation:** restrict the endpoint to authenticated users (a security plugin setting such as
  "disable REST API user enumeration", or a `rest_endpoints` filter), and confirm login uses
  rate limiting/2FA for admins. Check the author archive URLs (`/?author=1`) as well.
- **Verify fix:** the same GET returns 401/403 or an empty list.
- **Our side:** we never request WordPress user records; `author` ids are not requested or stored.

## SF-3  MCP endpoint authentication
- **Evidence:** the REST index lists `/mcp`, `/mcp/mcp-adapter-default-server`,
  `/woocommerce/mcp`, `/elementor-mcp-composer/v1.0.22/mcp-credentials`,
  `/elementor-mcp-composer/.../mcp-settings`, `/elementor/v1/mcp-proxy` and a Jetpack AI
  `mcp-settings` route. **We did not call them.** Names suggest tooling that can read or change
  site content and handle credentials.
- **Risk:** if any are reachable without strong authentication, an outsider could read or
  modify site data, or obtain credentials.
- **Remediation:** an admin should (1) identify which plugins add these routes, (2) disable
  unused MCP/AI-connector features, (3) confirm each remaining route returns 401/403 to an
  anonymous request, ideally by testing on staging, (4) restrict at Cloudflare/WP Engine if the
  routes are not needed publicly, (5) rotate any credentials stored by these plugins if exposure is
  suspected.
- **Verify fix:** anonymous requests to each route are rejected; owner records the result.

## SF-4  Stripe webhook signature verification
- **Evidence:** two Stripe-related POST routes exist: `/wc-stripe/v1/webhook` (WooCommerce
  Stripe plugin, which normally verifies signatures when a webhook secret is configured) and the
  **custom** `/altrulist-billing/v1/stripe`, whose code we have not seen. Not tested (POSTing
  would be a write attempt).
- **Risk:** an unverified webhook lets anyone forge "payment succeeded" events and obtain paid
  listings, or tamper with subscription state.
- **Remediation:** review the custom handler: it must verify the `Stripe-Signature` header with
  the endpoint's signing secret using Stripe's library (constant-time compare, timestamp tolerance),
  reject on failure *before* any processing, handle replays idempotently (store processed event
  ids), and return 2xx only after durable handling. Confirm the WooCommerce plugin has a webhook
  secret configured. Also confirm the webhook secrets are not stored in the theme/plugin code.
- **Verify fix:** a test-mode forged event (wrong signature) is rejected on staging; a genuine
  Stripe CLI test event is accepted.
- **Blocks:** subscription work (Phase 5) should not touch this route until it is reviewed.

## SF-5  GeoDirectory write routes
- **Evidence:** `POST/PUT/PATCH/DELETE` routes for listings, categories, reviews and settings are
  registered (normal for GeoDirectory). Not tested.
- **Remediation:** confirm anonymous writes are rejected on staging; consider a WAF rule that
  blocks non-GET requests to `/wp-json/geodir/v2/*` from anonymous clients.

## Related hygiene (low effort)
- Confirm WP Engine/Cloudflare rate limiting on `/wp-json/*` and `wp-login.php`.
- Keep Elementor, WooCommerce, Jetpack and GeoDirectory updated; remove unused plugins.
