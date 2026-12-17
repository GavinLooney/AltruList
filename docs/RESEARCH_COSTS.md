# Research operating-cost estimates

Prices from Anthropic's official pages read 2026-12-16 (web search: $10 per 1,000 searches; Haiku
5.5 $0.10 in / $0.50 out per MTok; Sonnet 5.5 $2 / $10). **Confirm current prices before relying on
these.** Own-site fetching (level 2) costs $0. These are estimates, not measurements: nothing has
been run live.

Per search, worst case reserved by the code: $0.01 fee + 9,000 input tokens + 300 output tokens

* Haiku 5.5: 0.01 + 0.0009 + 0.00015 ≈ **$0.011**
* Sonnet 5.5: 0.01 + 0.018 + 0.003 ≈ **$0.031**

Research usage profiles (searches per conversation, averaged over all conversations; hard cap 3):

* Low: 10% of conversations do independent research × 2 searches = 0.2
* Moderate: 30% × 2 = 0.6
* High: 60% × 3 = 1.8

| Conversations / month | Low (Haiku) | Moderate (Haiku) | High (Haiku) | Low (Sonnet) | Moderate (Sonnet) | High (Sonnet) |
|---|---|---|---|---|---|---|
| 100 | $0.22 | $0.67 | $2.00 | $0.62 | $1.86 | $5.58 |
| 1,000 | $2.22 | $6.66 | $19.98 | $6.20 | $18.60 | $55.80 |
| 10,000 | $22.20 | $66.60 | $199.80 | $62.00 | $186.00 | $558.00 |

Notes: no cache reuse is assumed (repeat lookups of a company within its TTL cost $0, so real cost
should be lower); search results are billed as input tokens (the 9,000 reserve is generous); the
ordinary Truly conversation cost (template replies today; optional validated intros later) is extra
and unchanged. Recommended setup: level 2 free for everyone; paid search only with Haiku 5.5, caps
of $0.10 per conversation, $5 per day, and a monthly cap set to the owner's budget. The
`ANTHROPIC_TEST_PLAN.md` $0.25 scope would allow at most ~22 worst-case Haiku searches.
