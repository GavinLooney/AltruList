# Configuring the Anthropic API key (and other secrets)

**Never** put keys in source, commits, logs, issues, or chat.

## Local development
1. `Copy-Item .env.example .env` (`.env` is git-ignored).
2. Set `ANTHROPIC_API_KEY=` in `.env` yourself, in your editor. Do not paste it into chat.
3. Even with a key set, paid calls stay blocked until `ALTRULIST_ALLOW_PAID_API_CALLS=true`.
   Leave it false until you authorize live testing.
4. Use a dedicated key per environment (dev/staging/prod) with a spend limit set in the
   Anthropic Console, so a leaked dev key has limited impact.

`load_settings()` reads the real environment first and a local `.env` second (real environment
variables win). The `.env` file is ignored when `ALTRULIST_ENV=production`.

## Anthropic model, token limits and spending controls
Truly uses a mock model unless every control below is set **and** the paid-API gate is open
(`ALTRULIST_ALLOW_PAID_API_CALLS=true`, no emergency shutdown). With any missing, the real backend refuses
to start. The model only writes a short generic intro; vendor facts are always code-rendered.

| Variable | Default | Meaning |
|---|---|---|
| `ANTHROPIC_API_KEY` | empty | Key; set locally in `.env` or via the secret manager, never in chat |
| `ANTHROPIC_MODEL` | empty | Model id; blank = backend disabled. Choose a small, cheap model |
| `ANTHROPIC_MAX_OUTPUT_TOKENS` | 300 | Per-call output cap |
| `ANTHROPIC_DAILY_TOKEN_BUDGET` | 0 | Daily input+output token cap; 0 = not authorized |
| `ANTHROPIC_DAILY_USD_BUDGET` | 0.0 | Daily USD cap; needs both prices below |
| `ANTHROPIC_PRICE_INPUT_PER_MTOK_USD` / `..._OUTPUT_...` | unset | Copy from the Anthropic pricing page |
| `TRULY_MAX_LLM_CALLS_PER_SESSION` | 10 | Per-conversation call cap |

Usage is recorded to a local JSONL file (token counts only, no message content) and shown in the
admin view. Budgets are enforced before each call; exceeding one falls back to the template intro.

## Staging / production
Store secrets in the host's secret manager (e.g. AWS Secrets Manager, GCP Secret Manager, GitHub
Actions encrypted secrets) and inject them as environment variables. Rotate keys on exposure.
Use test-mode Stripe keys and read-only WordPress credentials outside production.

## Code guarantees
- Secrets are read only via `altrulist.common.load_settings()` and are excluded from `repr()`.
- Do not log `Settings` fields directly; log only the non-secret flags.
- If a key is ever committed, revoke it immediately; deleting the commit is not enough.
