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
