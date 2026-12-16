# What I need from you (exact steps)

Rules: **never paste keys or passwords into chat.** Put secrets in your local `.env` (file is
git-ignored) or a password manager. Everything below is read-only or on staging. Do the items in
order; items 1-3 unblock the most.

## 1. Confirm business facts (5 minutes, reply in chat)
a. The public site says **$49/year**; the brief says **$50/year**. Which is the real current
   price, and what do existing customers pay?
b. What do vendors get free vs. paid today (listing, logo, featured placement, reviews, etc.)?
c. Roughly how many paying vendors exist? (Public listing count is 47, all in package 1.)
d. Are vendor emails meant to be public in listings?

## 2. WP Engine staging copy (no risk to production)
1. Log in at my.wpengine.com (User Portal) and open the **AltruList** install.
2. If a staging environment exists, note its URL. If not: **Environments -> Add environment ->
   Staging**, or use **Copy environment** from Production to Staging (this copies production to
   staging, it does not change production).
3. On staging, in the portal enable **Basic Auth / password protection** (Site settings) so it is
   not publicly indexed.
4. Tell me the staging URL (not the password).

## 3. Read-only look at the billing code (the main unknown)
On **staging** WP Admin:
1. **Plugins -> Installed Plugins**: screenshot the list with versions (or run
   `wp plugin list` in the WP Engine SSH Gateway if you use it).
2. Find the plugin or code snippet that provides `altrulist-billing`. Try
   **Plugins** (look for "AltruList"), then **Snippets** if a snippet plugin is installed.
   Export or copy its source into a file and put it in a folder outside the repo, e.g.
   `<a folder outside the repo>\altrulist-private\billing\`. Tell me the path. (Remove any keys first.)
3. **GeoDirectory -> Settings** and, if shown, **Pricing -> Packages**: screenshot the package list
   (names, prices, which fields/features each includes).
4. **WooCommerce -> Products**: screenshot the list (names, prices, status, subscription type).
5. **WooCommerce -> Settings -> Payments -> Stripe**: screenshot (hide any keys) showing test/live
   mode and webhook status.

## 4. Stripe read-only access (test mode first)
1. Open dashboard.stripe.com. Toggle **Test mode** on (top right).
2. **Developers -> API keys -> Create restricted key**. Name: `altrulist-discovery-readonly`.
3. Permissions: set **Read** on Products, Prices, Customers, Subscriptions, Invoices, Webhook
   Endpoints, Checkout Sessions; **None** on everything else. Create.
4. Paste the key into the `.env` file in your local repo folder as `STRIPE_SECRET_KEY=` yourself. Do not
   send it to me. (Test-mode only unless you later decide otherwise; never a full secret key.)
5. In **live mode** (no key needed), screenshot **Product catalog** (each product with prices and
   IDs), **Billing -> Subscriptions** (count by price, status filter Active) and
   **Developers -> Webhooks** (endpoint URLs and listened events, no secrets).
6. Answer: are annual vendor payments Stripe **Subscriptions** that auto-renew, or one-time
   charges? (Subscriptions page tells you.)

## 5. WordPress API access on staging (only if needed after 2-3)
Only if I need data beyond the public API (e.g. registration counts):
1. On staging: **Users -> Add New**, role **Shop manager** or a custom read-only role, username
   `altrulist-readonly`.
2. **Users -> that user -> Application Passwords**, name it `altrulist-dev`, click **Add New
   Application Password**, copy the value once.
3. Put it in `.env` as `WORDPRESS_BASE_URL=<staging url>`, `WORDPRESS_API_USER=altrulist-readonly`,
   `WORDPRESS_API_APP_PASSWORD=<value>`. Do not share it in chat.

## 6. Security follow-ups on production (optional, owner/admin decisions)
- Restrict `/wp-json/wp/v2/users` to logged-in users (e.g. via Wordfence, a "disable REST user
  enumeration" setting, or WP Engine support).
- Confirm the `/mcp` and `/elementor-mcp-composer` routes require authentication and are needed.
- Confirm the custom Stripe webhook verifies Stripe signatures.

## 7. Hosting and email (answers only, no access)
- Where should the Python service run, and what monthly budget? (Options: Google Cloud Run,
  AWS Lambda/App Runner, Fly.io, Render; I recommend a scale-to-zero container.)
- Which email provider hosts Chris Looney's business account (Google Workspace / Microsoft 365)?
  Sending domain? SPF/DKIM/DMARC status can be checked from DNS later.
- Approved sender name and signature text and the physical mailing address for CAN-SPAM.
- Anthropic: monthly spend cap you are comfortable with. (Set it in the Anthropic Console.)
