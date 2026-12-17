# Security review (2026-12-17): authentication, sessions, WordPress integration, remote admin

Method: code review of the new surfaces, automated tests (≈650), bandit (no high/medium after the https-only guards),
pip-audit (no known vulnerabilities), secret scan of the git history for the pushed commits, browser tests.

## Authentication (WordPress sign-in)
- Customers keep their existing WordPress login; Truly never sees a password. WordPress issues a 5-minute HS256 token
  (opaque `sub` = HMAC of the user id, role, display name; no email/phone). Truly pins HS256, checks signature (constant
  time), audience, `iat`/`exp` (+30 s leeway, 10 min max age), requires a 32+ char secret and accepts each `jti` once.
- Truly then issues its own HMAC-signed bearer token (30 days) held only in page memory (not localStorage/cookies), so
  there is no ambient credential and no CSRF surface for account APIs; CORS is limited to configured origins.
- Role claims are hints only; nothing in Truly grants privileges from them (admin is a separate token).
- Residual risks: the one-time token sits in the page source for its lifetime (XSS or a malicious third-party script on
  altrulist.com could steal it within 5 minutes); page caches must never cache pages for logged-in users; the shared
  secret must be rotated if leaked. Logout in WordPress does not revoke an issued Truly token (≤30 days): use short
  `TOKEN_TTL_S` if that matters.

## Account isolation and privacy
Every account API resolves the account from the token and only touches that account's items (tested with two accounts);
saved items store structured state, never message text; history saving is opt-in; export and erase are available;
profiles and items are never exposed to vendors or other organizations; verification applications keep the applicant's
email only in a separate file and never in public responses.

## Session management
Chat sessions: 256-bit random ids, idle/lifetime expiry, per-session rate limits, in memory only. Not a recovery
dependency. Multi-instance hosting would need a shared store.

## WordPress integration
Webhooks: HMAC-SHA256 over `timestamp.body`, 5-minute window, replay/duplicate rejection, body-size cap, content-free
payloads (ids only), hash-chained audit log. WordPress remains the system of record; Truly only reads public data.
The connector plugin could not be executed in this environment (no PHP) and must be tested on staging first.

## Remote administration
Off by default (loopback only). Remote needs: explicit admin token ≥32 chars from the environment, HTTPS via a trusted
proxy, optional IP allow-list, 5-failure/15-minute lock-out, derived (non-token) session cookie with HttpOnly +
SameSite=Strict + Secure, same-origin only, every action recorded in a hash-chained admin audit log. Recommendation:
keep the IP allow-list on and use a VPN/static IP; add a second factor at the proxy (e.g. Cloudflare Access) before
production.

## Findings fixed during this review
- Intermittent connection reset on oversize requests (unread body) → server drains a bounded amount before closing.
- Spend counters reset on restart → usage history is reloaded; added a lifetime spending ceiling.
- A single-slot verification application could be abused to lock a real owner out → bounded to 3 pending.
- `urllib` fetchers now refuse non-http(s) schemes.

## Still open
Add rate limits specific to the SSO and application endpoints beyond the global per-IP limiter; second factor for admin;
penetration test before public launch; database-backed storage; dependency pinning/lockfile and CI scanning.
