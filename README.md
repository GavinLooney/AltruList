# AltruList

Development repo for extending [AltruList](https://altrulist.com) (an existing WordPress
nonprofit-services directory) with subscriptions, the **Truly** AI concierge, the **Letitia**
outreach agent, an admin dashboard, and a mobile app.

**Status: Phase 3A (Truly directory search).** The AI backend is mocked and there are no Anthropic,
Stripe or email connections. The only live access is an optional read-only fetch of the public
directory API, which is off unless `ALTRULIST_LIVE_INTEGRATIONS=true`. See [ROADMAP.md](ROADMAP.md) and [CLAUDE.md](CLAUDE.md).

## Layout
| Path | Purpose |
|---|---|
| `src/altrulist/common` | Settings (env-driven) and safety gates |
| `src/altrulist/truly` | Concierge skeleton, grounded in directory listings |
| `src/altrulist/letitia` | Prospect model, suppression list, approval/send gates |
| `src/altrulist/directory` | Privacy-minimal snapshot, cache and relevance search |
| `src/altrulist/wordpress` | Read-only public GeoDirectory API client |
| `src/altrulist/stripe_integration` | Plan/pricing model + mock billing |
| `src/altrulist/admin` | Agent enable/disable registry, status snapshot |
| `tests/` | pytest suite |
| `docs/` | Decisions, assumptions, secrets guide |

## Quick start (Windows)
```powershell
py -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
.\.venv\Scripts\python -m pytest
```
Copy `.env.example` to `.env` for local settings. `.env` is git-ignored.

## Try Truly (local demo, mock AI)
```powershell
$env:ALTRULIST_LIVE_INTEGRATIONS = "true"      # allow one read-only fetch of the public directory
.\.venv\Scripts\python -m altrulist.truly --refresh -q "I need a grant writer in Ohio"
.\.venv\Scripts\python -m altrulist.truly --cache-only     # interactive, no network
```
The snapshot is cached in `data/local/` (git-ignored) and contains no emails or user records.

## Safety defaults
Live integrations, paid API calls, and outbound email are all **off** by default, and an
emergency shutdown flag blocks everything. See [docs/SECRETS.md](docs/SECRETS.md).
