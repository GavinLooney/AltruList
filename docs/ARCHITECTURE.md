# Recommended architecture (simplest, lowest cost)

Principle: **WordPress stays the system of record.** We add one small Python service beside it;
we do not migrate or restructure the site.

```
 Visitors / Mobile app
        |  chat widget (JS snippet in Elementor)         WP Engine (unchanged)
        v                                                 GeoDirectory, WooCommerce, Stripe plugin
  +------------------------+   read-only, public API            ^
  | AltruList service      |------------------------------------+
  | (Python, one container)|  nightly snapshot of /geodir/v2
  |  - Truly API           |
  |  - Letitia jobs (cron) |-----> Anthropic API (capped, cached)
  |  - Admin dashboard     |-----> Stripe (restricted read-only key)
  |  - SQLite/Postgres     |-----> Chris Looney's mailbox (LATER, only when authorized)
  +------------------------+
```

## Choices and why
| Area | Choice | Reason |
|---|---|---|
| Directory data | Nightly snapshot of public `geodir/v2` into the service DB | 47 listings; zero WP load; no admin creds; Truly can only cite real listings |
| Service | One small Python web service (e.g. FastAPI) in one container, scale-to-zero host | Lowest cost; one deploy; shared code (`altrulist.*`) |
| Datastore | SQLite to start, move to a small managed Postgres only if needed | Prospect and log data is small |
| Scheduler | Host's built-in cron / scheduled job calling Letitia entry points | No always-on workers |
| Truly UI | JS widget embedded in an Elementor HTML block | No theme rewrite; deployable to staging first |
| LLM cost control | Small model by default, prompt caching, per-day token budget, snapshot-based retrieval (no web search) | Predictable spend |
| Subscriptions | Add a Stripe Price + adjust existing WooCommerce/custom billing code; do not build new checkout | Preserves current customers and payment flow |
| Dashboard | Server-rendered pages on the same service behind login (+ 2FA if feasible) | No separate frontend project |
| Mobile | Expo/React Native app against our cached API; v1 = search, profiles, Truly | Avoids in-app-purchase rules at first |
| Secrets | Host secret manager; `.env` for local only | See `SECRETS.md` |
| Environments | local, staging (WP Engine staging + staging service), production | Required by project rules |

## What this deliberately avoids
Separate vector database, message queues, multiple agent processes, a headless WordPress rebuild,
and any write access to WordPress in Phases 3-5 beyond the billing change.

## Open risks
- Billing code in `altrulist-billing` is unknown; subscription work cannot be scoped until we read it.
- Vendor emails are public via the API; decide policy before Truly or the app expose them.
- Hosting provider not chosen (budget decision).
