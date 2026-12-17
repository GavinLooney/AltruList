# Continuous synchronization (Phase 3D)

WordPress remains the system of record. Everything here is **read-only** against WordPress and
runs locally; nothing is deployed or switched on by default.

## One pipeline, three triggers
All changes flow through `directory.changes.ChangeProcessor`:

| Trigger | Entry point | Cadence |
|---|---|---|
| Webhook (authenticated push) | `POST /api/webhooks/wordpress` (`web/app.py`) | near real time; needs the WordPress-side plugin (docs/WORDPRESS_PLUGIN.md), not built or installed |
| Incremental poll | `incremental_sync()` / `python -m altrulist.directory.sync --mode incremental` | every 15 min (scheduler) |
| Full reconcile | `--mode full` | nightly 03:00 UTC (scheduler) and manual |

Manual refresh and retry: admin buttons "Sync now", "Full reconcile", "Check site pages" (live-gated).
The scheduler (`SyncScheduler`) starts only with `python -m altrulist.web --scheduler` **and** live
integrations enabled.

## Processing rules
- **Duplicates**: event ids remembered (last 5000); identical content hash -> `unchanged`.
- **Out-of-order**: per-entity last-modified; older events -> `stale`. Deletes leave tombstones so a late
  upsert cannot resurrect a removed listing/review; a later legitimate re-publish still applies.
- **Safe removal**: unpublish/delete/suspend remove the listing from search. A poll/reconcile that would
  remove more than 30% of listings is treated as suspicious and ignored (cache kept).
- **Retries**: bounded exponential backoff (max 15 min) on API failures; after the cap the event is
  recorded `failed` and the last-known-good cache keeps serving. Truly adds a freshness note when the
  data is older than 48 h.
- **Reviews**: add/edit/delete recompute the listing's rating aggregate from the current set. Only
  approved reviews are ingested; author name/email are never requested or stored.
- **Registrations** (private): only per-day counts are kept (dashboard, owner-authorised). Payload dropped.
- **Public pages / FAQs / pricing**: `PageWatcher` does a conditional GET (10 s spacing) of an allow-list
  derived from `site_facts` source URLs, stores hashes and detected prices only, and raises an alert for a
  human. It never edits facts automatically.

## Audit and logs
`AuditLog` is hash-chained JSONL (kind, entity id, outcome, source, timestamp; no vendor content, no
secrets). `verify()` detects tampering. Dashboard shows last success, failures, new/updated/removed counts.

## Webhook authentication
HMAC-SHA256 over `"{timestamp}.{body}"` with `WP_WEBHOOK_SECRET`; headers `X-Altrulist-Timestamp` and
`X-Altrulist-Signature: sha256=<hex>`; 300 s tolerance; 64 KB cap; replay rejected by event id; per-IP
rate limit; HTTP 503 if no secret is configured. The secret never appears in `repr()` or logs.

## Not yet verified
The live site has **0 reviews**, so the review field names parsed by `review_from_api` are an assumption
(see ASSUMPTIONS.md). No live webhook has ever been received.
