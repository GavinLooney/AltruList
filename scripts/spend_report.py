"""Cumulative API spend vs configured limits (never prints the key).  python scripts/spend_report.py"""
import json
from pathlib import Path

from altrulist.common import load_settings

s = load_settings()
rows = [json.loads(x) for x in Path("data/local/llm_usage.jsonl").read_text().splitlines() if x.strip()]
by_purpose, by_day = {}, {}
for r in rows:
    k = r["purpose"].split(":")[0]
    by_purpose[k] = by_purpose.get(k, 0) + r["est_cost_usd"]
    by_day[r["day"]] = by_day.get(r["day"], 0) + r["est_cost_usd"]
total = sum(r["est_cost_usd"] for r in rows)
print(f"records: {len(rows)}   cumulative recorded spend: ${total:.4f}")
print("by purpose:", {k: round(v, 4) for k, v in sorted(by_purpose.items())})
print("by day:", {k: round(v, 4) for k, v in sorted(by_day.items())})
print(f"limits: lifetime ${s.anthropic_lifetime_usd_cap} | daily ${s.anthropic_daily_usd_budget} | research/day ${s.research_usd_per_day}")
cap = s.anthropic_lifetime_usd_cap
print("lifetime cap:", "NOT SET" if cap <= 0 else f"${cap:.2f}, remaining ${cap - total:.4f} ({total / cap:.0%} used)")
print("Note: estimates from token counts + list prices; the Anthropic Console is authoritative.")
