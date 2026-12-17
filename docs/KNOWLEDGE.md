# Vendor knowledge layer and retrieval evaluation (Phase 3D)

## Structured facts
`truly/knowledge.py` turns each listing into `Fact` records: specialties, organization sizes,
campaign scale, geography, pricing language, credentials, years in business. Each fact stores the
source (listing field), timestamp (listing modified), **provenance class** (`platform_record`,
`vendor_claim`, `customer_opinion`, `unknown`) and verification status (always `not_available`;
AltruList publishes no verification flag). Facts are rebuilt only for listings whose content hash changed.
Vendor claims are shown as claims and never raise credibility.

## Reviews (`truly/reviews.py`)
Rating, count, recency (24-month half-life), relevance to the requested service, recurring strengths and
concerns (a theme needs >=2 reviews), suspicious-pattern flags (bursts, duplicates counted once),
Bayesian shrink toward 3.5 (strength 3). Unverified reviews carry weight 0.7 and are labelled
"[reviewer opinions; not verified by AltruList]". No reviews is **never** a penalty (factor excluded).
Edited reviews replace the old text; deleted reviews stop influencing. Instruction-like review text is
never quoted.

## Retrieval options considered
| Option | Verdict |
|---|---|
| Keyword only (Phase 3A) | Failed: generic words drove ranking. |
| Structured gate + lexical (chosen) | Service-family compatibility is a hard gate; lexical scoring only orders qualified vendors. Free, explainable, deterministic. 47 listings do not justify more. |
| Embeddings / semantic | Deferred. Adds cost, an external dependency and opacity. The retriever is a narrow interface so it can be added when the directory exceeds a few hundred listings or synonym misses appear in feedback. |
| LLM-extracted needs (prepared, inert) | Model only structures the user's message into a validated schema; rules always run first. |

Only new/changed listings are reprocessed.
