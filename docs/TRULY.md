# Truly architecture (Phase 3B)
Flow: text -> `text.clean_input` -> `nlu` (needs) -> `matching.rank` (explainable factors) ->
`render` (code-rendered facts with provenance) -> optional validated LLM intro -> `grounding.audit_reply`.
Sessions (`session.py`), anonymous events (`events.py`), sync (`directory/sync.py`), budgeted
mock-by-default LLM (`llm.py`). See DECISIONS.md #17-24. Anthropic spend controls: set
`ANTHROPIC_MODEL`, token/USD budgets and per-Mtok prices; all default to disabled.
