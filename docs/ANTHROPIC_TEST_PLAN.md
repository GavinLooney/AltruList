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

## Phase 3F: how to run the authorized $0.25 test (owner steps; never paste the key into chat)
1. In the Anthropic Console create a NEW key named "altrulist-dev-test" with a monthly limit of $5 or less.
2. In `C:\Users\gavin\altrulist` create the file `.env` (it is git-ignored) with exactly:
   ```
   ALTRULIST_ENV=dev
   ALTRULIST_LIVE_INTEGRATIONS=true
   ALTRULIST_ALLOW_PAID_API_CALLS=true
   ANTHROPIC_API_KEY=<paste your key here, in the file only>
   ANTHROPIC_MODEL=claude-haiku-5-5
   ANTHROPIC_PRICE_INPUT_PER_MTOK_USD=0.10
   ANTHROPIC_PRICE_OUTPUT_PER_MTOK_USD=0.50
   ANTHROPIC_MAX_OUTPUT_TOKENS=300
   ANTHROPIC_DAILY_USD_BUDGET=0.15
   ANTHROPIC_DAILY_TOKEN_BUDGET=200000
   TRULY_MAX_LLM_CALLS_PER_SESSION=6
   RESEARCH_ENABLED=true
   RESEARCH_WEB_SEARCH_ENABLED=true
   RESEARCH_MAX_LEVEL=3
   RESEARCH_MODEL=claude-haiku-5-5
   RESEARCH_USD_PER_CONVERSATION=0.06
   RESEARCH_USD_PER_DAY=0.08
   RESEARCH_USD_PER_MONTH=0.08
   RESEARCH_SEARCHES_PER_CONVERSATION=3
   ```
   (Confirm the two prices against the Anthropic pricing page first; the script refuses to run
   if the budgets add up to more than $0.25.) Optionally edit the file with `notepad .env`.
3. Run: `.\.venv\Scripts\python scripts\anthropic_scoped_test.py` and send me the printed output
   (it never prints the key). Then delete the key from `.env` or revoke it in the Console.

## Results (executed 2026-12-17, model claude-haiku-5-5)
- Scoped test (`scripts/anthropic_scoped_test.py`): 7-message conversation; 3 model calls (intro ×2,
  needs extraction) and 3 independent web searches. Recorded spend ≈ $0.034 of the $0.25 authorization
  (Anthropic Console is authoritative). Search cap per conversation (3) enforced; a prompt-injection
  message was refused.
- Router check (`scripts/router_live_check.py`, web search off): 6 messages; the model chose answer,
  compare and contact tools correctly; ≈ $0.0014.
- Lesson: saving `.env` in an editor replaced the file and dropped pre-filled settings; the key line was
  preserved by appending settings rather than rewriting the file.
