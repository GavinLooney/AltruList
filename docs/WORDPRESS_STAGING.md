# Connecting a STAGING WordPress site to Truly (exact steps; nothing here touches production)

Prerequisite: a staging copy of altrulist.com (host's "staging" feature or a clone) and a staging Truly URL,
e.g. `https://truly-staging.onrender.com` (after you approve hosting).

1. **Generate three secrets** (32+ random chars each; e.g. `python -c "import secrets;print(secrets.token_urlsafe(32))"`):
   `WP_SSO_SECRET`, `WP_WEBHOOK_SECRET`, `ACCOUNT_TOKEN_SECRET`. Plus `ALTRULIST_ADMIN_TOKEN`. Store them in the host's
   secret manager (Render → Environment). Never paste them into chat, git or WordPress admin pages.
2. **Truly side**: set the environment from `render.yaml`; set `TRULY_EXTRA_ARGS=--allow-origin https://<staging-site>`;
   deploy; confirm `https://<truly>/healthz` returns `{"ok": true}`; run `python -m altrulist.preflight`.
3. **WordPress side (staging only)**: copy `wordpress-plugin/altrulist-truly/` to `wp-content/plugins/` (or `mu-plugins/`
   as a single file), then add to `wp-config.php`:
   ```php
   define('ALTRULIST_TRULY_BASE_URL', 'https://<truly-staging-host>');
   define('ALTRULIST_TRULY_SSO_SECRET', '<same as WP_SSO_SECRET>');
   define('ALTRULIST_TRULY_WEBHOOK_SECRET', '<same as WP_WEBHOOK_SECRET>');
   define('ALTRULIST_TRULY_LISTING_TYPES', 'gd_place');   // confirm the GeoDirectory post type on your site
   ```
   Activate the plugin. Remove any other snippet that loads the widget. Check the role mapping in
   `altrulist_truly_role()` against the roles your UsersWP registration forms really assign.
4. **Caching**: exclude pages for logged-in users from page/CDN caching (the plugin sets `DONOTCACHEPAGE`; some CDNs
   ignore it). A cached page would serve one member's one-time sign-in token to others.
5. **Test sync**: edit a staging listing (title, category, website), publish/unpublish one, add and approve a review.
   Within seconds the Truly admin → "Directory sync" shows the event; chat should reflect the change. Then stop the
   plugin and confirm the 15-minute poll still catches changes (`--scheduler` is on in the Docker command).
6. **Test sign-in**: log in to staging WordPress as a test nonprofit user; the widget shows "Signed in"; save a provider,
   a comparison, an RFP; log out and in as a second test user and confirm they cannot see the first user's items.
7. **Test verification**: submit `/verify` as a test vendor; approve in Truly admin with your name; confirm the badge
   appears on that provider's card; revoke it; confirm it disappears.
8. Soak for 3–7 days (docs/LAUNCH.md). Production installation needs your separate written approval.

What the plugin sends/receives: signed change notices with a listing id only (no personal data; registrations are
counts only); a 5-minute sign-in token holding an opaque id, role and display name (no email/phone).
Not verified here: the PHP could not be executed in this environment (no PHP); run it on staging first.
