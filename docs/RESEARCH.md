# Controlled research (Truly + Letitia shared layer)

Status: **implemented and tested against fictional fixtures only. No live web request and no paid
call has ever been made by this code.** Everything is OFF by default.

## 1. Provider evaluation (official docs read 2026-12-16; owner must re-confirm before activation)

| Option | Finding | Verdict |
|---|---|---|
| Anthropic web search tool (`web_search_20260318`) | $10 per 1,000 searches ($0.01/search) plus normal token cost (results count as input tokens). `max_uses`, `allowed_domains`/`blocked_domains`, citations always on, failed searches not billed, errors return HTTP 200 with a `web_search_tool_result_error`. `allowed_callers:["direct"]` turns off dynamic filtering (no code-execution tool; simpler, ZDR-compatible). Org admins can restrict it in the Console. | **Used for independent-source research (levels 3–4).** Same vendor/key/bill we already plan to use. |
| Anthropic web fetch tool | No extra fee beyond tokens, but it can only fetch URLs already present in the conversation, has no JavaScript rendering, and its docs warn about exfiltration when untrusted content mixes with sensitive data. | **Not used.** Our own fetcher does the same job for $0 with stricter controls. |
| Own `SafeFetcher` (stdlib) | Free. SSRF guard on every hop, robots.txt, rate limit, size/type caps, no login/paywall bypass. | **Used for official-site research (level 2).** |
| Brave Search API / Tavily | Would add a second vendor, key, bill and privacy review for no capability we lack. | **Not added.** `SearchProvider` is a protocol; adding one is a one-file change if Anthropic search proves insufficient. |

Selected architecture: **own fetcher for the company's site ($0) + Anthropic native search for
independent sources (≈$0.011/search with Haiku 5.5), behind flags and budgets.**

## 2. Research levels (auto-selected, cheapest sufficient)

1. **Directory** – answer from the verified AltruList listing and saved research. $0.
2. **Official company website** – homepage + up to `RESEARCH_PAGES_PER_REQUEST` ranked same-site pages. $0.
3. **Independent sources** – up to 2 searches (query = listing name + city + state + fixed topic phrase). Paid.
4. **Comparative** – level 3 for two companies. Paid.

`research/planner.py` maps each question kind to the level it needs, skips the network when every
needed topic is fresh in the cache, clamps to `RESEARCH_MAX_LEVEL` (default 2), and when level 3 is
wanted but search is off falls back to level 2 and tells the customer what it could not check.

## 3. Evidence and verification

Every stored fact has: company id, source URL and title, source type, retrieval date, publication
date (when the search result gives one), content hash, short supporting excerpt, verification
status, confidence and a `simulated` flag. Source types shown to customers: *AltruList listing*,
*company's own website*, *independent source*, *customer opinion (unverified)*, *verified
qualification*, *unverified claim*, *AI analysis*, *unknown*.

* **Identity check** (`extract.verify_identity`): domain and name tokens must agree; a mismatch
  discards the page. Search hits need an identity score ≥ 0.75 and a hit naming another state
  without the listing's state/city is set aside as a namesake.
* **A company's own claims never raise credibility** (credibility stays the separate assessment
  from Phase 3D); independent corroboration requires ≥ 2 independent domains.
* **Conflicts** (several phone numbers, different titles for one person, differing amounts) are
  recorded and shown, never silently resolved.
* **Retrieved text is untrusted data.** Only short excerpts that pass `safe_excerpt` are stored
  (instruction-like text is dropped); the model never writes vendor facts, code renders them.

## 4. Public contact model

Only from retrieved official pages: email, phone, website, contact page, booking link, named
person + title, address. Never guessed, never inferred from a name, never taken from the WordPress
API. `plan_contact` prefers a named relevant person, orders channels booking > email > phone >
form > address, keeps one booking link, and says plainly when nothing was found. Anti-harvesting:
bulk/"all of them" requests are refused; at most 3 companies' contact details per conversation.
`audit_reply` blocks any email/phone not in the published-contacts allow-list. Truly never sends
mail, submits forms or contacts anyone; it drafts text with `[placeholders]` for the customer.

## 5. Cache and freshness

`research_cache.json` (git-ignored under `data/local/`): per company facts, evidence, contacts,
conflicts, per-topic retrieval dates, page content hashes. Re-fetching a page whose hash changed
replaces what came from that URL (automatic invalidation). TTL days: contact/booking/pricing 14,
reputation/news 30, leadership/services 90, credentials/coverage 120, clients 180, case studies
365; override with `RESEARCH_TTL_DAYS_<TOPIC>`. Replies state the retrieval date. Stored apart
from WordPress data; WordPress remains the system of record. *Not yet wired:* automatic
invalidation when the WordPress sync sees a changed website/category (a one-line hook for the next
phase).

## 6. Security safeguards (all covered by `tests/test_research.py`)

http(s) only, ports 80/443, no credentials in URLs, no IP literals, no internal names, DNS result
must be public (rebinding-safe because resolution is checked per hop), ≤ 3 redirects each
re-validated, 600 KB cap, html/text only, robots.txt honoured (401/403 on robots = disallowed),
401/402/403 pages treated as restricted and never bypassed, per-host rate limit, concurrency
limit, prompt-injection text dropped, lookalike companies set aside, no customer data in search
queries, search tool restricted (`max_uses:1`, `allowed_callers:["direct"]`), emergency shutdown
and a dashboard switch stop all research immediately.

## 7. Spending controls

`RESEARCH_SEARCHES_PER_CONVERSATION` (3), `RESEARCH_SEARCHES_PER_DAY` (50), `RESEARCH_PAGES_PER_REQUEST`
(4), `RESEARCH_CONCURRENCY` (2), `RESEARCH_MAX_OUTPUT_TOKENS`, `ANTHROPIC_MAX_ATTEMPTS`, and USD caps
`RESEARCH_USD_PER_CONVERSATION/DAY/MONTH` which **default to 0 = paid search blocked**. Before every
attempt (retries included) the worst case (search fee + 9,000 input tokens + max output) is checked
against all three caps; failed attempts are recorded. Costs: see `RESEARCH_COSTS.md`.

## 8. Shared Truly/Letitia layer

* `ProposalQueue`: cited, non-simulated, non-low-confidence findings become *pending proposals*;
  approval needs a named reviewer; output is an owner change list only (nothing writes WordPress).
* `ExternalLeads`: providers found for unmet requests (generic service + state only), deduped
  against directory domains/names, labelled "external, not an AltruList member". Simulated leads
  never influence Letitia's priorities. No outreach exists.

## 9. Activating live research (needs the owner's explicit authorization)

Official-site only (free): `RESEARCH_ENABLED=true`, `ALTRULIST_LIVE_INTEGRATIONS=true`.
Plus independent search (paid): `RESEARCH_WEB_SEARCH_ENABLED=true`, `ALTRULIST_ALLOW_PAID_API_CALLS=true`,
`ANTHROPIC_API_KEY`, `RESEARCH_MODEL` (e.g. `claude-haiku-5-5`), `ANTHROPIC_PRICE_*` per MTok, non-zero
`RESEARCH_USD_*` caps, `RESEARCH_MAX_LEVEL=3`. Run the scoped test in `ANTHROPIC_TEST_PLAN.md` first.

## 10. Live results and known extraction limits (2026-12-17, official sites, read-only)
Tested 12 real listings. Works well on server-rendered sites (team pages, contact pages, menus). Known limits:
a listing website that no longer resolves (reported as a possibly outdated listing); sites whose robots.txt
blocks all automated reads (respected, nothing read); script-rendered content is not executed (we read menus,
meta descriptions and embedded server HTML only; a headless-browser tier is a separate, costlier decision);
generic marketing copy can yield low-value "services" lines; testimonial names are no longer mistaken for
leadership; statistics ("$475 million raised") are no longer mistaken for prices.
