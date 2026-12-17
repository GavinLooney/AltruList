# Architecture decisions

1. **Python `src/` layout, setuptools, pyproject.toml.** Standard, no extra tooling. Heavy
   dependencies (`anthropic`, `stripe`) are optional extras, installed only when needed.
2. **Protocol + mock + gated live client** per integration, so development never touches live systems.
3. **Central fail-closed safety gates** (`common/safety.py`); emergency shutdown overrides all.
4. **Stripe module named `stripe_integration`** to avoid shadowing the `stripe` package.
5. **Pricing in integer cents**; annual compare-at price derived as 12 x monthly ($60).
6. **Agents default disabled**; Letitia sending needs flag + limit + approval + not suppressed.
7. **Python 3.15 locally** (only version installed); `requires-python >= 3.11`. Confirm the
   deployment target's Python version in a later phase.

8. **Letitia is internal; sender is Chris Looney's account.** No Letitia email identity. Sender
   name/email/signature come from `OUTREACH_SENDER_*` and sending is blocked if unset. Replies go to
   his inbox. Prospects are typed vendor/nonprofit and must carry at least one public source URL
   before approval (guards against invented facts).
9. **`.env` loading is built in (no python-dotenv).** Real environment wins over `.env`; `.env` is
   ignored when `ALTRULIST_ENV=production`. Phase 1 originally documented `.env` but never read
   it; fixed in the closeout.
10. **Production Python target: 3.12 or 3.13 (to confirm with host).** See docs/COMPATIBILITY.md.
11. **Truly reads the public GeoDirectory API only (Phase 3A).** No WordPress credentials.
    The client sends GET requests only, requests an explicit `_fields` whitelist, and builds
    models from a whitelist, so email/phone/contact/LinkedIn/author data is never requested or
    cached. Emails and phone numbers inside descriptions are scrubbed. Gated by `require_live`.
12. **Rate limit defaults to 10 s between requests**, matching robots.txt `Crawl-delay: 10`.
    A full sync is about 3 requests (about 20-30 s) once per day.
13. **Grounding by construction:** vendor facts are rendered by code from the snapshot; the model
    only writes optional intro prose using `{{listing:ID}}` placeholders and is validated
    (unknown ids, URLs/emails/phones, unmatched listing names, unrecognised capitalised terms all
    cause a safe template to be used). No matches means the model is never called.
    Residual risk: lowercase invented claims in prose cannot be fully detected, which is why prose is
    limited to a short intro and all details come from the cards.
14. **Search is dependency-free lexical ranking** (weighted TF-IDF over category/name/description,
    small stemmer, synonyms tied to real category names, soft location boost). With 47 listings an
    embedding/vector store would add cost and complexity without benefit. Revisit past a few hundred.
15. **Weak-match floor:** a result must hit a category/name, or at least two query terms, or at
    least half of them. Found necessary on real data (a lone word like "review" matched unrelated
    descriptions).
16. **Location is a soft signal**: in-area vendors are boosted, nationwide vendors slightly,
    out-of-area vendors are shown but labelled. "Private Address" placeholders are treated as empty.

## Phase 3B decisions
17. **The model never writes vendor-specific text.** Vendor facts, fit explanations, comparisons
    and quotes are rendered by code from snapshot data; the LLM may only write a short validated
    generic intro. Final replies pass `audit_reply` (URLs, contacts, names) or fall back to a safe
    message. Replaces the Phase 3A capitalized-word check.
18. **Sessions:** 256-bit ids, indistinguishable unknown/expired, idle 30 min, 4 h max, caps on
    sessions/turns/rate; only structured needs are kept, in memory; `forget()` supported.
19. **Credibility is separate from matching relevance and from listing status.** Paid fields
    (package_id/featured) are never ingested. Vendor claims are labelled and never raise it.
20. **Matching factors are weighted, configurable, and renormalized** when data is missing.
21. **Sync** diffs by id, logs ids/counts only, keeps the cache when the result looks suspicious.
22. **Anonymous events** use closed schemas (state-level region only) for Letitia/dashboard.
23. **Anthropic backend is inert**: requires paid-API gate, model, non-zero budgets and prices.
24. Site/subscription answers come from `site_facts` only; price shown as $49/yr pending owner
    confirmation; $5 monthly is not mentioned until verified.

## Phase 3C decisions
25. **Stdlib HTTP server instead of FastAPI**: no new dependencies for a local app; the request
    handler (`web/app.py`) is framework-free, so it can move behind FastAPI/WSGI later.
26. **Session id in the JSON body, no cookies** for chat; admin alone uses an HttpOnly cookie.
27. **Widget in a shadow DOM, textContent only, strict CSP** so malicious vendor text cannot run.
28. **Real Anthropic test is a written plan only** (docs/ANTHROPIC_TEST_PLAN.md).

## Phase 3D decisions
29. **Intent is structured**: service families (taxonomy) with core/related categories; the primary
    service persists across refinements and is reset only by an explicit topic change.
30. **Goal vs budget**: money cues decide; a fundraising target is never a consulting budget.
31. **Qualification gate**: a vendor must deliver the requested service family to be listed; generic
    words never rank; fewer results are preferred to padding.
32. **Budget fit is never assumed** without published pricing.
33. **One change pipeline** (webhook/poll/reconcile), idempotent, stale-guarded, hash-chained audit.
34. **Retrieval**: structured gate + lexical; embeddings deferred (docs/KNOWLEDGE.md).
35. **Anthropic spend accounting reserves the worst case before every attempt** and records failed and
    retried attempts; SDK retries are disabled; model output is validated against a closed vocabulary.
36. **Freshness note** when data is older than 48 h; last-known-good cache otherwise.

## Phase 3E decisions (conversational intelligence + controlled research)
37. **Follow-ups are classified before search**: a message that refers to a company ("this company",
    "the first one", "the California company", "them", "the other") or asks to contact / draft /
    prepare / compare / evaluate is answered about that company, never as a new vendor search. A
    genuinely ambiguous reference gets one clarifying question. Decision-stage memory lives in the
    session (original recommendation order, focus, discussed, rejected, comparisons, stage).
38. **Research architecture**: own `SafeFetcher` for official sites ($0) + Anthropic native web search
    for independent sources (one vendor, cited, ~$0.011/search with Haiku); Brave/Tavily not added;
    Anthropic web fetch not used (see docs/RESEARCH.md).
39. **Research is off by default and fails closed**: flags + live/paid gates + USD caps default to 0;
    worst case is reserved before every attempt; emergency shutdown and a dashboard switch override.
40. **Contacts only from retrieved official pages**, never guessed or from the WordPress API; the audit
    allows only published contacts; bulk requests refused; max 3 companies per conversation.
41. **Retrieved web text is untrusted data**; code renders facts with source links; simulated (fixture)
    research is always labelled as test fixtures.
42. **External providers** are labelled "not an AltruList member", never ranked with members, and
    recorded as leads for Letitia; research findings go to a human-approval proposal queue and never
    write WordPress.

## Phase 3F decisions
43. **Compatibility is categorical** (confirmed / potential / mismatch / unknown) with the source of each
    judgement; a numeric coverage figure is optional, off by default, weights configurable.
44. **Research enriches credibility only through independent corroboration**; the company's own
    statements add *claims*, customer opinions never raise the level; fixtures never enrich anything.
45. **Listing changes purge/expire cached research** (website change = purge; category/area change = services
    and coverage expire); extraction rule changes bump the cache schema.
46. **RFP drafts are customer-owned text**: built by interview, exportable (md/html/txt), never sent or published.
47. **Verified badges come only from human-approved, cited research findings**; the recommendation
    advantage is capped at 0.10, default 0, and cannot promote providers that fail the service gate.
48. **Truly brand**: original SVG T mark in AltruList blue/teal; widget builds it via DOMParser (no innerHTML).

## Phase 3G decisions (AI routing, accounts, verification, remote admin)
49. **AI tool selection** (`truly/router.py`): when a paid backend is active, a Haiku call picks ONE tool
    per message from a closed enum (answer, search, official-site research, independent research, contact
    info, compatibility, compare, RFP, clarify). Output is strict JSON; unknown keys/actions, company refs
    outside the numbered context, unsafe answer text (URLs, phones, emails, markup, prices, claim words,
    company names) invalidate the decision and the rules handle the message. The model never sees ids,
    vendor text, reviews or web content and never writes vendor facts; every selected tool runs through
    the same handlers, gates, budgets and audits as before. Greeting/thanks/bye/reset/memory/about and
    manipulation, and bulk-contact requests, never reach the model. Router calls count against
    `TRULY_MAX_LLM_CALLS_PER_SESSION` and the budget guard (≈$0.0002 each with Haiku 5.5).
50. **Accounts and saved items** (`accounts/`): opaque ids, email only for identity, saved items stored as
    structured snapshots (listing ids, needs summary, RFP answers), never message text; items are
    exportable and erasable; tokens are HMAC-signed with expiry. Sign-in for production is NOT built (needs
    outbound email or WordPress SSO); local email sign-in exists only when `ALTRULIST_DEV_ACCOUNTS=true`
    and is refused when `ALTRULIST_ENV=production`.
51. **Verification applications** (`truly/applications.py`): providers submit evidence links; only a named
    human reviewer's approval creates an approved proposal, which is the sole input to badges. No payment
    path; applicant email lives only in the applications file.
52. **Remote admin** is off by default (loopback only). When enabled it additionally needs a 32+ char token
    from the environment, HTTPS via a trusted proxy, an optional IP allow-list and 5-failure lock-out; the
    admin cookie holds a derived value, never the token.
53. **Web server AI is opt-in** (`python -m altrulist.web --ai`) and falls back to the mock if any paid-API
    gate, key or budget is missing. `python -m altrulist.preflight` validates deployment configuration
    without printing secrets.
