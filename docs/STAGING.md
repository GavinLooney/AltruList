# Staging deployment preparation (nothing is deployed or purchased yet)

1. Build: `docker build -t truly .` (see `Dockerfile`; runs as non-root, data in `/data`, health at `/healthz`).
2. Environment (names only; values from the host's secret manager):
   `ALTRULIST_ENV=staging`, `ALTRULIST_LIVE_INTEGRATIONS=true` (read-only WordPress sync),
   `ALTRULIST_ADMIN_TOKEN` (32+ random chars), `ALTRULIST_ADMIN_REMOTE=true`, `ALTRULIST_TRUST_PROXY=true`,
   `ALTRULIST_ADMIN_ALLOWED_IPS` (your office/home IPs), `WP_WEBHOOK_SECRET`; AI only after approval:
   `ALTRULIST_ALLOW_PAID_API_CALLS=true`, `ANTHROPIC_API_KEY`, model/price/budget settings (docs/ANTHROPIC_TEST_PLAN.md).
3. Run `python -m altrulist.preflight` against that environment; it must show 0 blocking problems.
4. Start with `python -m altrulist.web --host 0.0.0.0 --port 8765 --scheduler --allow-origin https://<staging-site>`
   (add `--ai` only when authorized). Terminate HTTPS at the host's proxy.
5. Persistent disk mounted at `/data` for the snapshot, caches, proposals, applications and audit logs.
6. Smoke test: `/healthz`, a chat, `/admin` (HTTPS + token + IP), a manual sync, the emergency switch.
7. Soak with staff for 3–7 days before any public traffic; production follows docs/LAUNCH.md.
