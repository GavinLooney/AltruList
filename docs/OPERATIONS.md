# Operations: storage, backups, monitoring, recovery, emergency shutdown

## Persistent storage (what lives where)
All state is under `<working dir>/data/local/` (in Docker: `/data/data/local` on the mounted persistent disk):
`accounts.json` (accounts, profiles, saved items), `verification_applications.json`, `research_proposals.json`,
`research_cache.json`, `directory_snapshot.json`, usage logs (`llm_usage.jsonl`, `research_usage.jsonl`), audit logs
(`sync_audit.jsonl`, `admin_audit.jsonl`, hash-chained), `truly_events.jsonl` (anonymous). Writes are atomic
(temp file + rename). Sessions (live chat state) are intentionally in memory only and are never needed for recovery.
Spend counters are rebuilt from the usage logs on start, so a restart never resets spending limits.
Single instance only until a database store replaces the JSON files (docs/HOSTING.md).

## Backups
`python scripts/backup.py backup --keep 14` writes `backups/truly-data-<time>.tar.gz` + SHA-256 (never includes `.env`).
Schedule it daily (Render cron job; or Task Scheduler locally) and copy the archive off the server (object storage /
your own drive). Render persistent disks also support snapshots; use both. Test a restore monthly:
`python scripts/backup.py verify FILE` and restore into an empty directory.

## Recovery
1. Stop the service (or enable the pause switch). 2. Restore: `python scripts/backup.py restore FILE --data data/local --force`.
3. Start; `/healthz` must return ok; admin → Directory sync → run "Full reconcile" to re-pull WordPress (system of record).
4. Run `python -m altrulist.preflight`. If audit logs fail verification, treat the host as compromised: rotate every secret.
Accounts and saved items exist only in Truly's store; WordPress, Stripe and listings are unaffected by any Truly restore.

## Monitoring
- External uptime monitor on `https://<truly>/healthz` (1-minute interval, alert by email/SMS).
- Admin dashboard (`/admin`): sync health, data age, errors, rate limits, AI/search spend vs. limits, verification queue
  and expiring badges, research budget denials. Check daily during the soak, weekly after.
- Spend: `python scripts/spend_report.py` (estimates; the Anthropic Console is authoritative). The in-app lifetime cap
  (`ANTHROPIC_LIFETIME_USD_CAP`) disables paid calls automatically when reached.
- Alerts to set up on the host: disk >80%, restarts, 5xx rate.

## Emergency shutdown
- **Admin → Emergency shutdown**: chat paused, paid backend swapped for the mock, research disabled, audit-logged.
- **Hard stop**: set `ALTRULIST_EMERGENCY_SHUTDOWN=true` (all live/paid/outbound actions fail closed) and redeploy,
  or suspend the Render service. The WordPress site is unaffected: the widget simply shows a friendly error.
- **Secrets leaked**: rotate `ANTHROPIC_API_KEY` (Console), `WP_SSO_SECRET`, `WP_WEBHOOK_SECRET`, `ACCOUNT_TOKEN_SECRET`,
  `ALTRULIST_ADMIN_TOKEN`; rotating `ACCOUNT_TOKEN_SECRET` signs everyone out (they sign back in via WordPress).
