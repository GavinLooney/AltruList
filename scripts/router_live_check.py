"""Scoped live check of the AI router (counts against the $0.25 authorization; web search off).
Run:  .\\.venv\\Scripts\\python scripts\\router_live_check.py   (never prints the key)"""
import os
import sys
from datetime import date

os.environ["RESEARCH_WEB_SEARCH_ENABLED"] = "false"  # no $0.01 searches in this check

from altrulist.common import load_settings
from altrulist.directory import DirectoryIndex, SnapshotCache
from altrulist.research.factory import build_research
from altrulist.truly import EventLog, Truly
from altrulist.truly.llm import AnthropicBackend, UsageTracker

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
            "Honestly our board is nervous about a number that big. What should we do before hiring anyone?",
            "OK. Between the first two, which would suit a team of three people better, and what do we still not know?",
            "Does the second one have any independent track record we can lean on?",
            "Good. Turn all this into something I can send to firms."]:
    r = t.handle(sid, msg)
    print(f"\n> {msg}\n[{r.kind}] llm_used={r.llm_used} notes={[n for n in r.notes if n.startswith('ai_')]}\n{r.text[:600]}")
spent = sum(x["est_cost_usd"] for x in usage.records)
print(f"\nTotal recorded model spend so far: ${spent:.4f} (this check: ${spent - already:.4f})")
