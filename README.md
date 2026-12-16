# AltruList

Development repo for extending [AltruList](https://altrulist.com) (an existing WordPress
nonprofit-services directory) with subscriptions, the **Truly** AI concierge, the **Letitia**
outreach agent, an admin dashboard, and a mobile app.

**Status: Phase 1 (foundation).** Everything is mocked. Nothing connects to the live site, Stripe,
email, or the Anthropic API. See [ROADMAP.md](ROADMAP.md) and [CLAUDE.md](CLAUDE.md).

## Layout
| Path | Purpose |
|---|---|
| `src/altrulist/common` | Settings (env-driven) and safety gates |
| `src/altrulist/truly` | Concierge skeleton, grounded in directory listings |
| `src/altrulist/letitia` | Prospect model, suppression list, approval/send gates |
| `src/altrulist/wordpress` | Directory client interface + mock |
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

## Safety defaults
Live integrations, paid API calls, and outbound email are all **off** by default, and an
emergency shutdown flag blocks everything. See [docs/SECRETS.md](docs/SECRETS.md).
