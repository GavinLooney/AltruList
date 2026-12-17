"""Local, read-only check: research real listings' OFFICIAL sites and print what was found.
Run with RESEARCH_ENABLED=true ALTRULIST_LIVE_INTEGRATIONS=true. No search, no paid API, no writes
except data/local/research_cache.json."""
import sys
from datetime import date

from altrulist.common import load_settings
from altrulist.directory import SnapshotCache
from altrulist.research import plan
from altrulist.research.factory import build_research

st = load_settings()
assert st.research_enabled and st.live_integrations, "enable research flags in the environment"
snap = SnapshotCache("data/local/directory_snapshot.json").load()
stack = build_research(st)
svc = stack.service
ids = [int(a) for a in sys.argv[1:]]
for l in snap.listings:
    if l.id not in ids:
        continue
    p = plan("research_company", company_ids=[l.id], cache=svc.cache, today=date.today(), enabled=True,
             search_enabled=False, max_level=2)
    r = svc.researched(l, p, "livecheck", date.today())
    print(f"\n=== {l.id} {l.name} ({l.website}) identity={r.identity} pages={r.pages} live={r.live} "
          f"from_cache={r.from_cache} simulated={r.simulated}")
    for lim in r.limitations: print("  LIMIT:", lim)
    for f in r.facts[:14]: print(f"  [{f.topic}/{f.confidence}] {f.text[:110]}  <{f.evidence_url}> {f.retrieved_on}")
    for c in r.contacts[:6]: print(f"  CONTACT {c.kind}: {c.value[:70]}  person={c.person!r}")
    for c in r.conflicts: print("  CONFLICT", c.topic, c.values)
