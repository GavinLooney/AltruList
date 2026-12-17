# Roadmap

## CURRENT PRIORITIES (set 2026-12-17): grow the business at $0 recurring technology cost
Truly's public launch is **postponed, not cancelled** (see docs/TRULY_REACTIVATION.md; Truly is in standby: paid features off).
Immediate priorities, in order: 1) vendor recruitment, 2) directory expansion, 3) nonprofit customer acquisition,
4) website traffic growth, 5) SEO improvement, 6) vendor membership conversion, 7) revenue generation, 8) low-cost vendor
verification. Retained for later: project marketplace, AI-powered RFP distribution, personalized nonprofit accounts, mobile
apps, annual AltruList Excellence Awards (FUTURE_FEATURES.md). Next development candidate: Letitia in local, human-supervised,
zero-recurring-cost mode (docs/LETITIA_PLAN.md). Any recurring expense needs separate approval.

## Founding Member acquisition (set 2026-12-17)
- Done locally: Letitia funnel DB, dashboard/report CLI, milestone + coverage reports, unsent draft/engagement
  templates, verified credibility registry (see docs/FOUNDING_MEMBER_PROGRAM.md).
- Next (needs owner approval): offer terms and $49/$50 pricing; Chris's sender account + CAN-SPAM details;
  WordPress staging to implement the 6-month trial; then supervised prospect research (L2) and first drafts.

## History (earlier phases)

Each phase needs owner review before the next begins. No live-system change, deploy, payment,
email, or paid API call happens without explicit authorization.

**Sequencing principle:** Truly depends only on the *public* directory API, so it proceeds now.
Subscription work depends on unresolved WordPress/Stripe admin answers (see
docs/PHASE2_ACCESS_REQUESTS.md) and runs on a separate, unblocked-when-ready track.

- **Phase 1 - Foundation (done).**
- **Phase 2 - Public discovery (done).** docs/DISCOVERY.md, ARCHITECTURE.md, SECURITY_FINDINGS.md.
- **Phase 3A - Truly directory search foundation (done, awaiting review).** Read-only public
  GeoDirectory client (pagination, dedupe, timeouts, retries, 10 s rate limit), privacy-minimal
  snapshot cache, relevance search (categories, names, descriptions, locations, synonyms), empty-
  category and no-result handling, grounded response design, mock AI backend, CLI demo, tests.
- **Phase 3B - Truly conversational intelligence (done, awaiting review).** Multi-turn sessions
  (isolated, expiring, no raw text kept), rule-based NLU into structured needs, clarifying
  questions, comparisons, code-rendered grounded replies with reply audit, explainable
  configurable matching, separate evidence-based credibility, anonymous demand/feedback events,
  incremental sync with diff/log/fallback, Letitia recruitment-priority hook, dashboard
  summary, and a **mocked** Anthropic backend behind the paid-API gate with budget guards.
  Real Anthropic activation remains blocked until the owner authorizes it.
- **Phase 3C - Truly service and widget (local web app + widget built, awaiting review; staging/production embed, TLS and scheduled sync pending authorization).** Small authenticated-by-design HTTP API serving Truly,
  scheduled directory sync (deployment needs authorization), JS chat widget for Elementor, tested on WP Engine **staging**
  before any production embed. Optional voice input/output after text is solid.
- **Phase 3D - Intelligent marketplace and continuous synchronization (built locally, awaiting
  review).** Structured intent (service families, goal vs budget, refinements, topic change),
  qualification-gated matching, review/knowledge layers, one change pipeline (webhook/15-min
  poll/nightly reconcile, audit log, stale/duplicate guards), page watcher, prepared-but-inert
  Anthropic structured extraction with full spend accounting, extended local dashboard, simulation
  demo. Pending owner authorization: WordPress plugin (docs/WORDPRESS_PLUGIN.md), scheduler/webhook
  deployment, any paid API activation.
- **Phase 4 - Admin dashboard (v1).** Authenticated; Truly usage, API cost, system health,
  agent logs, enable/disable and emergency shutdown. Letitia and revenue panels added as those
  data sources come online.
- **Phase 4 additions (Truly dashboard controls).** Sync health, vendor verification queue,
  matching performance, recommendation quality (feedback), Letitia coverage-gap view.
- **Later Truly intelligence (scheduled).** Owner-added GeoDirectory fields (pricing range,
  verified credentials, nonprofit experience, years in business, references, budget band,
  AltruList verification status) feed the vendor profile; evidence-based review/rating data as it
  appears; tune matching weights from feedback; Letitia ingests demand ranking (Phase 6).
- **Phase 5 - Subscriptions (blocked until owner answers).** Needs the price decision
  ($49 vs $50), free-vs-paid feature list, billing-code export, Stripe read access. Then: Stripe
  test-mode $5 monthly Price, annual price kept, existing subscribers untouched, staging rollout,
  webhook review (SF-4) first.
- **Phase 6 - Letitia research (drafts only).** Internal assistant; two tracks: vendor
  acquisition and nonprofit customer acquisition. Prospect DB, dedupe (including against existing
  listings), source URLs for every fact, qualification, personalised drafts. No sending.
- **Phase 6b - Letitia vendor intelligence and data quality (third responsibility, not yet
  built).** Research existing vendors for outdated profiles, documented credentials, nonprofit
  experience, specialties, geography, pricing and independent reputation evidence. Each finding
  stores source, date, provenance and verification status; profile updates go to a human
  approval queue; nothing overwrites WordPress automatically. Approved intelligence then feeds
  Truly's matching and credibility.
- **Phase 7 - Letitia outreach (explicit authorization required).** Human approval queue,
  unsubscribe, suppression, duplicate prevention, sending limits, emergency shutdown, CAN-SPAM.
  All mail goes only through Chris Looney's designated business account with his approved name,
  address and signature; replies return to his inbox. No connection until authorized.
- **Phase 8 - Mobile app.** Expo/React Native evaluation, then search, profiles, Truly, accounts.
  Vendor subscriptions stay on the website unless store rules are reviewed.
- **Phase 9 - Production rollout.** Scheduled cloud operation, monitoring, backups, go-live review.

## Owner-driven security track (parallel, not blocking Truly)
Remediate SF-1 to SF-5 in docs/SECURITY_FINDINGS.md on staging first. SF-4 blocks Phase 5.

## Phase 3E (built locally, awaiting review): conversational intelligence + controlled research
Follow-up intents, company memory, public-contact guidance, email/consultation/proposal help,
research levels 1–4 (levels 3–4 inert), evidence + cache, budgets, dashboard, shared proposal/lead
queues. **Next:** owner review → authorize level-2 live test on staging data → scoped paid-search test
(docs/ANTHROPIC_TEST_PLAN.md) → wire WordPress-change cache invalidation → Letitia research agent.
