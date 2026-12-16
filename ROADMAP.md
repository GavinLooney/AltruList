# Roadmap

Each phase needs owner review before the next begins. No live connection, deploy, payment, email,
or paid API call happens without explicit authorization.

- **Phase 1 – Foundation (done):** structure, safety gates, mocks, tests, docs, `.env` loading.
- **Phase 2 – Discovery (read-only):** inventory the WordPress site (listing data model, free vs.
  paid features, Stripe plugin/integration, existing prices/subscribers) from a staging copy or
  owner-provided exports. Finalize docs/ASSUMPTIONS.md.
- **Phase 3 – Subscriptions:** Stripe test-mode only: $5/mo price, $50/yr with $60 strikethrough and
  17% savings messaging; migration plan that preserves existing subscribers; staging rollout.
- **Phase 4 – Truly MVP:** read-only directory client, Anthropic backend with cost caps and
  caching, grounded answers, conversation memory, web widget on staging.
- **Phase 5 – Admin dashboard:** authenticated; health, usage, API cost, agent toggles, logs.
- **Phase 6 – Letitia (research only):** internal assistant covering two tracks: vendor acquisition
  and nonprofit customer acquisition. Prospect DB with type, source URLs, dedupe, qualification;
  drafts only, no sending. Personalization uses only sourced facts; no invented relationships.
- **Phase 7 – Letitia outreach:** approval queue, CAN-SPAM compliance, unsubscribe, suppression,
  duplicate prevention, send limits, kill switch. Messages go out only through Chris Looney's
  designated business email account with his approved name, address and signature; replies return
  to his inbox. Connecting the account and sending require explicit owner authorization.
- **Phase 8 – Truly extras:** voice, mobile polish, registration/subscription assistance.
- **Phase 9 – Mobile app:** React Native/Expo evaluation, then directory search, profiles, Truly,
  account management (watch app-store payment rules for subscriptions).
- **Phase 10 – Production rollout:** scheduled cloud operation, monitoring, backups, go-live review.
