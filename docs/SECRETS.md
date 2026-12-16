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

## Staging / production
Store secrets in the host's secret manager (e.g. AWS Secrets Manager, GCP Secret Manager, GitHub
Actions encrypted secrets) and inject them as environment variables. Rotate keys on exposure.
Use test-mode Stripe keys and read-only WordPress credentials outside production.

## Code guarantees
- Secrets are read only via `altrulist.common.load_settings()` and are excluded from `repr()`.
- Do not log `Settings` fields directly; log only the non-secret flags.
- If a key is ever committed, revoke it immediately; deleting the commit is not enough.
