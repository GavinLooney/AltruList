"""CLI: python -m altrulist.letitia <command>. Local only; sends nothing, contacts no one."""

from __future__ import annotations

import argparse
import json
import sys

from altrulist.directory.cache import SnapshotCache
from altrulist.letitia import drafts, reports
from altrulist.letitia.funnel import DEFAULT_DB, FunnelError, ProspectDB, Stage


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="letitia")
    ap.add_argument("--db", default=DEFAULT_DB)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add"); a.add_argument("organization")
    a.add_argument("--type", default="vendor"); a.add_argument("--website", default="")
    a.add_argument("--category", default=""); a.add_argument("--state", default="")
    a.add_argument("--source", default=""); a.add_argument("--source-url", default="")
    s = sub.add_parser("fact"); s.add_argument("id", type=int); s.add_argument("url"); s.add_argument("text")
    m = sub.add_parser("move"); m.add_argument("id", type=int); m.add_argument("stage")
    m.add_argument("--by", default=""); m.add_argument("--plan", default=""); m.add_argument("--note", default="")
    d = sub.add_parser("draft"); d.add_argument("id", type=int)
    e = sub.add_parser("engagement"); e.add_argument("kind")
    mt = sub.add_parser("metric"); mt.add_argument("name"); mt.add_argument("value", type=float)
    for n in ("report", "milestones", "growth", "list"):
        sub.add_parser(n)
    ns = ap.parse_args(argv)
    snap = SnapshotCache("data/local/directory_snapshot.json").load()
    db = ProspectDB(ns.db, snap)
    try:
        if ns.cmd == "add":
            p, created = db.add(ns.organization, ns.type, website=ns.website, category=ns.category,
                                state=ns.state, source=ns.source, source_url=ns.source_url)
            print(("added" if created else "duplicate of"), p.id, p.organization,
                  "(already listed in AltruList)" if p.existing_listing else "")
        elif ns.cmd == "fact":
            db.add_source(ns.id, ns.url, ns.text); print("recorded")
        elif ns.cmd == "move":
            p = db.advance(ns.id, Stage(ns.stage), by=ns.by, plan=ns.plan, note=ns.note)
            print(p.id, p.stage.value)
        elif ns.cmd == "draft":
            p = db.get(ns.id)
            dr = drafts.vendor_invitation(db, ns.id) if p.ptype == "vendor" else drafts.nonprofit_outreach(db, ns.id)
            print(dr.banner, "\nSubject:", dr.subject, "\n\n" + dr.body, "\n\nUnresolved:", dr.unresolved)
        elif ns.cmd == "engagement":
            dr = drafts.engagement_draft(ns.kind)
            print(dr.banner, "\nSubject:", dr.subject, "\n\n" + dr.body)
        elif ns.cmd == "metric":
            db.record_metric(ns.name, ns.value); print("recorded")
        elif ns.cmd == "report":
            print(reports.render_text(reports.funnel_report(db)))
        elif ns.cmd == "milestones":
            print(json.dumps(reports.milestone_report(db), indent=2))
        elif ns.cmd == "growth":
            print(json.dumps(reports.coverage(db), indent=2))
        elif ns.cmd == "list":
            for p in db.all():
                print(p.id, p.ptype, p.stage.value, p.organization, p.category)
    except (FunnelError, ValueError) as exc:
        print("error:", exc, file=sys.stderr); return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
