# Phase 2 discovery findings

Method: about 25 read-only GET requests to https://altrulist.com on 2026-12-16 (homepage, public
pages, `/wp-json/` index, public GeoDirectory/WooCommerce Store endpoints). No logins, no POST/PUT/
DELETE, no form submissions, no Stripe access. Raw responses were kept outside the repo; no
personal data from listings is stored here, only aggregate counts.

Legend: **VERIFIED** = observed directly. **INFERRED** = reasonable reading of evidence.
**UNKNOWN** = needs admin access (see `PHASE2_ACCESS_REQUESTS.md`).

## 1. Verified facts

### Platform
- WordPress on **WP Engine**, behind **Cloudflare** (response headers).
- Theme `hello-elementor`; **Elementor 4.4.1** + Elementor Pro; **Yoast SEO 28.9**; Jetpack;
  Popup Maker; Ninja Forms.
- Directory: **GeoDirectory** (custom post type `gd_place`, REST base `listings`) with
  `geodir_advance_search_filters`. Accounts: **UsersWP**. Commerce: **WooCommerce**.
- Stripe: **WooCommerce Stripe gateway** (REST namespace `wc-stripe/v1`, including a `webhook`
  route) **and a custom namespace `altrulist-billing/v1`** with a single `POST /stripe` route.
  The custom code is unknown to us and is probably a custom plugin or snippet.
- 1,340 REST routes are registered. Also present: `mcp` / `woocommerce/mcp` /
  `elementor-mcp-composer` routes (see Security observations).

### Directory
- **47 published listings**, **59 categories** (many currently empty, e.g. Legal Services,
  Auctions, Photography; largest: Communications and Marketing 13, Coaching and Mentoring 12,
  Campaign Management 11). All 47 listings use GeoDirectory `package_id = 1`; none is featured.
  Latest listing modification seen: 2026-11-25.
- Listing fields exposed by the API: title, description, category (+ per-category info fields),
  logo, street/city/region/country/zip, lat/long, service area and distance, website, LinkedIn,
  contact name, email, phone, rating, featured, package id.
- Public pages: `/` , `/about/`, `/find-your-expert/` (search + category index),
  `/join-our-pro-network/`, `/contact-us/`, `/login/`, `/register/`, `/my-account/`,
  `/add-listing/` (requires login). `/pricing/` does not exist (404).
- Sitemap: `/sitemap_index.xml` (Yoast). robots.txt sets `Crawl-delay: 10`.

### Registration and pricing as shown to the public
- `/join-our-pro-network/` says: **"New provider listings cost $49 per year."** Vendors create an
  account, submit a listing for review, and are **charged only after approval**. Searching is free
  for nonprofits.
- **This conflicts with the brief's "$50 annual" figure.** The public site says $49. Do not change
  pricing until the owner confirms which is correct (and what existing customers actually pay).
- The only WooCommerce product visible to the public Store API is **"Free Place" ($0)**. Paid
  products, if any, are not publicly listed.

### REST API suitability for Truly
- `GET /wp-json/geodir/v2/listings` (with `per_page`, `page`, `_fields`, search/category params),
  `/listings/categories`, `/listings/fields`, `/locations/*`, `/types`, `/markers` all respond
  **without authentication** and return structured JSON with totals in `X-WP-Total` headers.
- `per_page` appears capped at 50 (page 1 returned 50 rows for 47 listings, with duplicates
  across the response; pagination beyond the last page returns HTTP 400). Truly's ingest must
  de-duplicate by `id`.
- **Conclusion:** the public API is sufficient for Truly's directory search with no WordPress
  admin access and no new plugin. With only 47 listings, a full snapshot is tiny.

## 2. Security / privacy observations (details and remediation: docs/SECURITY_FINDINGS.md)
1. **Contact emails are public through the API** for all 47 listings (and also appear as a
   `mailto:` link on the public listing page, checked on one listing).
   Anyone can bulk-harvest them. Decide whether that is intended. Truly must not surface vendor
   emails in chat unless the owner approves.
2. **`/wp-json/wp/v2/users` is public** and lists 49 users (display names, slugs, profile URLs).
   This enables login-name enumeration. Common mitigation: restrict that endpoint.
3. **MCP-related REST routes are registered** (`/mcp`, `/woocommerce/mcp`,
   `/elementor-mcp-composer/.../mcp-credentials`). I did not probe them. An admin should confirm
   they require authentication and are intended.
4. The custom `altrulist-billing/v1/stripe` POST route takes no declared arguments. It is likely a
   webhook receiver; confirm it verifies Stripe signatures. Not tested.
5. GeoDirectory write routes (`POST/PUT/DELETE listings`) exist and must require auth; not tested
   (testing would be a write attempt).

## 3. Unverified / assumptions (need admin or Stripe access)
- How the $49/$50 charge happens: WooCommerce product, GeoDirectory Pricing Manager package,
  or the custom `altrulist-billing` code. All 47 listings are `package_id=1`, so package id does
  **not** appear to distinguish paid from free. Which listing features are free vs. paid is unknown.
- Whether annual payments are real **Stripe Subscriptions** (auto-renewing) or one-time charges
  renewed manually. This decides how a $5 monthly plan and any migration must work.
- Existing Stripe Products/Prices/customers/subscriber count; webhook endpoints and events.
- Whether any monthly plan already exists.
- WP Engine staging environment, plugin/version inventory beyond the public HTML, and the source of
  the custom billing code.
- Email provider for Chris Looney's account and the sending domain's SPF/DKIM/DMARC state.
- Hosting location for the new Python services.
- Whether vendor email addresses on listings were collected with consent for AltruList use.

## 4. Integration requirements

### Truly
- Read-only listing access: public `geodir/v2` endpoints are enough. Build the real
  `LiveDirectoryClient` against them (paginate, de-dup, `_fields` to limit payload).
- Cache a snapshot (refresh e.g. daily) so chat traffic never hits WP Engine and cost stays flat.
- Hard rule: only recommend listings present in the snapshot; show the listing URL as the source.
- Needs: Anthropic key (spend cap), a hosting spot for a small API, and a chat widget embedded via
  Elementor (HTML/JS widget) on staging first. No WordPress admin credentials are required.
- Registration/subscription assistance (later) only links to existing pages; Truly never takes
  payments or handles card data.

### Letitia
- Does not need WordPress at all except to exclude existing vendors (match against the listing
  snapshot by website domain) and to track conversions (new listings/registrations).
- Needs its own datastore (prospects, suppression, send log, approvals), a scheduler, and later
  an authorized path to Chris Looney's mailbox. Drafts only until authorized.
- Conversion tracking needs either WP admin read access or a periodic export of new registrations.

### Management dashboard
- Data sources: Truly/Letitia logs (own DB), Anthropic usage, listing snapshot (registrations),
  Stripe (read-only restricted key: revenue/subscriptions), host health checks.
- Must be authenticated; run on the same small service as the agents.

### Mobile app
- Directory search/profiles: same public `geodir/v2` data, ideally through our own cached API so
  the app is insulated from WordPress changes. Truly: same chat API.
- Accounts: UsersWP/WordPress auth is not yet characterized; needs a decision (e.g. WP Application
  Passwords vs. JWT plugin vs. webview login). Do this after staging access.
- Subscriptions: Apple/Google may require in-app purchase for digital subscriptions sold in-app.
  Safest first version: directory + Truly only; vendors subscribe on the website.

## 5. Stripe information needed for the $5 monthly plan
See `PHASE2_ACCESS_REQUESTS.md` for exact steps. In short: the current Product/Price objects and
IDs, whether renewals are Stripe Subscriptions, subscriber counts by price, the webhook endpoints
and handled events, and how the custom `altrulist-billing` code and the WooCommerce gateway each
use them. Then the plan is: add a **new Price** (monthly, $5) to the existing Product in **test
mode**, leave the existing annual Price untouched (existing subscribers keep it), and teach the
site/webhook code to accept the new price.
Open decision: annual price **$49 vs. $50** and the strikethrough/savings math
($60 and $10/17% are right for $50; for $49 the savings are $11, about 18%).
