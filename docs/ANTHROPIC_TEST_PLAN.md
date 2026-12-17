# Controlled real-Anthropic integration test plan (NOT executed; needs owner authorization)

Goal: confirm the real backend works under a tiny spending cap before any public use.
The model only writes a short generic intro; vendor facts stay code-rendered.

**Preconditions (owner does these):** create a dedicated API key with a low monthly limit in the
Anthropic Console; put it in `.env` yourself (never in chat); pick a small model id; copy
current per-million-token prices from the Anthropic pricing page.

**Settings for the test run** (`.env`, local only, `ALTRULIST_ENV=dev`):
`ALTRULIST_ALLOW_PAID_API_CALLS=true`, `ANTHROPIC_MODEL=<small model>`,
`ANTHROPIC_MAX_OUTPUT_TOKENS=150`, `ANTHROPIC_DAILY_TOKEN_BUDGET=20000`,
`ANTHROPIC_DAILY_USD_BUDGET=0.25`, both `ANTHROPIC_PRICE_*` set,
`TRULY_MAX_LLM_CALLS_PER_SESSION=3`. Expected worst case: under $0.25 total.

**Steps**
1. Offline: `pytest` green; confirm admin shows budgets and "paid calls enabled: no".
2. Enable the gate; run 10 scripted prompts (find, clarify, compare, refine, off-topic,
   injection attempt) via the CLI, not the public web app.
3. Check: intros pass `validate_intro`; no vendor names/URLs/numbers from the model; replies
   still pass `audit_reply`; fallback template used on any rejection.
4. Check usage JSONL (`data/local/llm_usage.jsonl`): tokens/cost per call, no content.
5. Budget test: set `ANTHROPIC_DAILY_TOKEN_BUDGET=300`; confirm calls stop and Truly degrades
   to template intros without errors. Then restore the cap.
6. Failure test: invalid key / network off; confirm graceful template fallback.
7. Cost review: actual vs expected; decide go/no-go. Revoke or lower the key afterwards.

**Abort if:** spend exceeds the cap, any vendor fact comes from the model, or the audit blocks
more than ~10% of replies.

## Phase 3D revisions
- **Two kinds of call**: (a) the generic intro, (b) optional structured needs extraction
  (`extract_needs`), used only when the rules found no service in a request-like message. The extraction
  call sends only the user's message and the closed vocabulary (category names, intents, specialties);
  never vendor text. Output is validated against that vocabulary; invalid output is discarded.
- **Spend math** counts input tokens + output tokens for **every attempt**, including retries and failed
  requests (`:retry` / `:failed` purposes in the usage log). The worst case (input estimate + max output) is
  reserved **before each attempt**, so a retry can never push spend past the budget. SDK-internal retries
  are disabled; `ANTHROPIC_MAX_ATTEMPTS` (default 2, hard cap 3) is the only retry loop.
- **Worst-case estimate for this test**: 10 prompts x up to 2 calls x 2 attempts x (~900 input + 150
  output tokens) ~ 42,000 tokens; with the daily token cap of 20,000 the cap, not the estimate, bounds
  spending. Owner must insert current per-million-token prices; do not rely on figures in this repo.
- **Extra steps**: send 3 messages with no obvious service ("our group wants to bring in more annual
  support, who can guide us") and confirm a validated extraction (check usage log has `extract_needs`);
  send a prompt-injection message and confirm no change to rules/format; force a 500 (invalid base URL)
  and confirm both attempts are logged as `:failed`/`:retry` and counted against the budget.
- **Emergency shutdown** (`ALTRULIST_EMERGENCY_SHUTDOWN=true` or the admin button) stops all calls and
  swaps in the mock backend.

## Phase 3E: research test (still NOT executed; within the original $0.25 scope)
Only after written authorization: set the gates in docs/RESEARCH.md §9 with `RESEARCH_USD_PER_CONVERSATION=0.05`,
`RESEARCH_USD_PER_DAY=0.25`, Haiku 5.5 prices, then run ONE conversation that asks for a company's
reputation (≤ 3 searches, ≈ $0.03–0.04). Check the dashboard cost against the provider invoice, the
cited sources, and that no customer data appears in the logged query. Abort on any mismatch.
