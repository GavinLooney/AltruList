"""Scoped live check of the AI router (counts against the $0.25 authorization; web search off).
Run:  .\\.venv\\Scripts\\python scripts\\router_live_check.py   (never prints the key)"""
import os
import sys
from datetime import date

os.environ["RESEARCH_WEB_SEARCH_ENABLED"] = "false"  # no $0.01 searches in this check

from altrulist.common import load_settings  # noqa: E402
from altrulist.directory import DirectoryIndex, SnapshotCache  # noqa: E402
from altrulist.research.factory import build_research  # noqa: E402
from altrulist.truly import EventLog, Truly  # noqa: E402
from altrulist.truly.llm import AnthropicBackend, UsageTracker  # noqa: E402

CAP = 0.25
s = load_settings()
if not (s.allow_paid_api_calls and s.live_integrations and s.anthropic_api_key):
    sys.exit("NOT RUNNING: gates/key not configured")
usage = UsageTracker("data/local/llm_usage.jsonl")
already = sum(r["est_cost_usd"] for r in usage.records)
if already > CAP - 0.05:
    sys.exit(f"NOT RUNNING: ${already:.4f} already recorded")
stack = build_research(s, tracker=usage)
t = Truly(DirectoryIndex(SnapshotCache("data/local/directory_snapshot.json").load()),
          AnthropicBackend(s, tracker=usage), events=EventLog(), research=stack.service,
          external_leads=stack.leads, research_gate=stack.gate, today=date.today(),
          max_llm_calls_per_session=12)
sid = t.start_session()
for msg in ["We're a small nonprofit hoping to raise $1 million. Who could help us?",
            "Before we pick anyone, what does a feasibility study actually involve?",
            "We're in Southern California. Which of those firms looks most relevant to us?",
            "How would I get in touch with the first one?",
            "We want something formal we can send to a few firms so they can bid.",
            "Tell me a joke about cats."]:
    r = t.handle(sid, msg)
    print(f"\n> {msg}\n[{r.kind}] llm_used={r.llm_used} notes={[n for n in r.notes if n.startswith('ai_')]}\n{r.text[:350]}")
spent = sum(x["est_cost_usd"] for x in usage.records)
print(f"\nTotal recorded model spend so far: ${spent:.4f} (this check: ${spent - already:.4f})")
