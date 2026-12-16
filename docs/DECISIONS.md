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
