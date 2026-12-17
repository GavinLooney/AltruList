# Hosting options and expected monthly cost (researched 2026-12-17; official pricing pages; nothing purchased)

| | Staging | Production (low traffic) |
|---|---|---|
| **Render** | ~$13 (web $7 + Postgres $6 + 1 GB disk $0.25) | ~$27 (web $7 + Postgres $19 + 5 GB disk $1.25); ~$45 if the 2 GB web tier is needed |
| **Fly.io** | ~$8 (512 MB machine $3.69 + Developer Postgres $4) | ~$46 with Basic Postgres ($38 + storage); ~$11 with the $4 Developer Postgres, which pauses when idle and is capped at 5 GB / 20 connections (not recommended for production) |
| **Hetzner VPS** (self-managed) | ~$6–8 | ~$14–16 (2 GB server + backups); you run Docker, Postgres, TLS and backups yourself |

Notes and caveats (from the vendors' pages): Render's free web tier sleeps after 15 min and has no persistent disk;
its free Postgres expires after 30 days and has no backups, so staging needs the paid tiers (~$13). Render paid Postgres
includes point-in-time recovery (3-day window on Hobby tiers). Fly.io volume snapshots are daily, kept 5 days; Managed
Postgres Basic keeps 10-day backups. Hetzner's pricing page showed all create buttons as unavailable when read, and
US plans cost more than EU; no managed database. Not verified: Render's included Postgres storage per plan, wake-up
latency on Fly autostop, VAT/tax, bandwidth overages.

**Recommendation:** Render for staging and production. It is the simplest to operate for a non-DevOps owner
(managed TLS, health checks, managed Postgres with point-in-time recovery, Docker deploys) at roughly $13/mo staging
and $27/mo production before API usage. Hetzner is the cheapest but shifts backup, patching and TLS work to us.
Anthropic usage is separate and capped by in-app budgets (see docs/RESEARCH_COSTS.md).

**Storage note:** the current code stores accounts, saved items, caches and logs as JSON files under `data/`.
That works on a Render persistent disk (one instance). A Postgres store is the next step for multi-instance
and stronger backup guarantees; the `AccountStore` interface is small so it can be swapped.
