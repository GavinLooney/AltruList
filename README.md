# AltruList

Development repo for extending [AltruList](https://altrulist.com) (an existing WordPress
nonprofit-services directory) with subscriptions, the **Truly** AI concierge, the **Letitia**
outreach agent, an admin dashboard, and a mobile app.

**Status: Phase 3C (Truly conversation engine + local web app and widget).** The AI backend is mocked and there are no Anthropic,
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
.\.venv\Scripts\python -m altrulist.directory.sync     # refresh the cache (read-only GETs, ~10 s apart)
.\.venv\Scripts\python -m altrulist.truly --cache-only  # interactive chat, no network
```
Chat commands: `:needs` (what Truly remembers), `:forget`, `:categories`, `:good N` / `:bad N`
(rate result N), `:refresh`, `:quit`. Add `-q "text"` for a one-shot question.
Example conversation: "I need help with a website for our food bank" -> "we have 5000 budget, in
Ohio" -> "compare the first two" -> "tell me more about the first one".
The snapshot is cached in `data/local/` (git-ignored) and contains no emails or user records.

## Try Truly in the browser (local web app)
```powershell
.\.venv\Scripts\python -m altrulist.web
```
Open **http://127.0.0.1:8765/** (floating chat launcher) or **/chat** (full screen). The terminal
prints a private admin URL (`/admin?token=...`) showing sync health, anonymous demand, feedback and
API usage. Uses the cached directory and the mock AI; see [docs/WEB.md](docs/WEB.md).

### Phase 3D additions
```powershell
.\.venv\Scripts\python -m altrulist.truly.simulate     # simulated website changes (in memory only)
.\.venv\Scripts\python -m altrulist.web --scheduler    # optional 15-min sync loop (needs live integrations on)
.\.venv\Scripts\python -m altrulist.directory.sync --mode incremental   # or --mode full
```
The webhook endpoint (`POST /api/webhooks/wordpress`) is disabled until `WP_WEBHOOK_SECRET` is set.
See [docs/SYNC.md](docs/SYNC.md), [docs/KNOWLEDGE.md](docs/KNOWLEDGE.md),
[docs/WORDPRESS_PLUGIN.md](docs/WORDPRESS_PLUGIN.md).

## Safety defaults
Live integrations, paid API calls, and outbound email are all **off** by default, and an
emergency shutdown flag blocks everything. See [docs/SECRETS.md](docs/SECRETS.md).

### Phase 3E: follow-ups and controlled research
Conversation now continues after recommendations ("Who should I contact?", "Draft an intro email",
"How does Covenant compare with Alford Group?"). Research is **off** by default; see
[docs/RESEARCH.md](docs/RESEARCH.md) and [docs/RESEARCH_COSTS.md](docs/RESEARCH_COSTS.md). Tests use
fictional fixtures only (`tests/research_fixtures.py`): `.\.venv\Scripts\python -m pytest tests/test_followup.py tests/test_research.py`.
Flags: `RESEARCH_ENABLED`, `RESEARCH_WEB_SEARCH_ENABLED`, `RESEARCH_MAX_LEVEL`, `RESEARCH_USD_PER_*`.

### Phase 3F: live research, compatibility, comparisons, RFPs, Truly branding
- Truly page `/truly`, logo concepts `/logos`, vendor-page demo `/vendor-demo` (`data-listing-id` on the script tag).
- Real official-site check: `RESEARCH_ENABLED=true ALTRULIST_LIVE_INTEGRATIONS=true .\.venv\Scripts\python scripts\live_site_check.py 302 536`
- Browser tests (Edge via Playwright): start the app, then `.\.venv\Scripts\python scripts\browser_check.py http://127.0.0.1:8765 <admin-token>`
- Scoped paid test (after you configure `.env`, see docs/ANTHROPIC_TEST_PLAN.md): `scripts\anthropic_scoped_test.py`
- Launch plan: [docs/LAUNCH.md](docs/LAUNCH.md)
