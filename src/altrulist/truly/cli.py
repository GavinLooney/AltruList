"""Local command-line demo of Truly (mock AI backend; no paid API calls).

    python -m altrulist.truly                  # interactive chat (uses cache; refreshes if >24h old)
    python -m altrulist.truly -q "grant writer in Ohio"
    python -m altrulist.truly --refresh        # force a read-only sync of the public directory
    python -m altrulist.truly --cache-only     # never touch the network

In chat: :needs  :forget  :categories  :good N  :bad N  :refresh  :help  :quit
Live fetching requires ALTRULIST_LIVE_INTEGRATIONS=true (env or .env).
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from altrulist.common import load_settings
from altrulist.directory import DirectoryIndex, SnapshotCache, load_directory
from altrulist.directory.service import DirectoryUnavailable
from altrulist.directory.sync import DEFAULT_SYNC_LOG, SyncLog
from altrulist.truly import EventLog, MockLLM, Truly
from altrulist.truly.events import DEFAULT_EVENT_LOG
from altrulist.wordpress import GeoDirClient

HELP = ("Commands: :needs (what I remember)  :forget  :categories  :good N / :bad N (rate result "
        "N)  :refresh  :quit")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m altrulist.truly", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-q", "--query", help="answer one question and exit")
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--cache-only", action="store_true")
    ap.add_argument("--cache", type=Path, default=None)
    ap.add_argument("--no-log", action="store_true", help="do not write anonymous event logs")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

    settings = load_settings()
    cache = SnapshotCache(args.cache) if args.cache else SnapshotCache()
    slog = SyncLog(DEFAULT_SYNC_LOG)

    def fetch():
        print("Fetching public directory data (read-only, ~10s between requests)...",
              file=sys.stderr)
        return GeoDirClient(settings).fetch_snapshot()

    def load(force: bool):
        return load_directory(cache, None if args.cache_only else fetch, force_refresh=force,
                              log=slog)

    try:
        loaded = load(args.refresh)
    except DirectoryUnavailable as e:
        print(f"Error: {e}\nTip: set ALTRULIST_LIVE_INTEGRATIONS=true to allow a read-only fetch "
              "of the public directory, or run with an existing cache.", file=sys.stderr)
        return 2
    for note in loaded.notes:
        print(f"Note: {note}", file=sys.stderr)
    snap = loaded.snapshot
    events = EventLog(None if args.no_log else DEFAULT_EVENT_LOG)

    def build(snapshot):
        return Truly(DirectoryIndex(snapshot), MockLLM(), events=events,
                     max_llm_calls_per_session=settings.truly_max_llm_calls_per_session, clock=time.time)

    truly = build(snap)
    age_h = (time.time() - snap.fetched_at) / 3600
    print(f"Directory: {len(snap.listings)} providers, {len(snap.categories)} categories "
          f"(source: {loaded.source}, data age: {age_h:.1f}h). AI backend: MOCK.\n")

    def say(q: str) -> None:
        r = truly.ask(q)
        print(f"\nTruly: {r.text}\n")
        if r.quick_replies:
            print("  Try: " + " | ".join(f"“{x}”" for x in r.quick_replies) + "\n")

    if args.query:
        say(args.query)
        return 0
    print("Hi, I'm Truly. " + HELP)
    last_ids: list[int] = []
    while True:
        try:
            q = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not q:
            continue
        low = q.lower()
        if low in {":quit", ":q", "quit", "exit"}:
            return 0
        if low == ":help":
            print(HELP)
        elif low == ":needs":
            say("what do you remember about me?")
        elif low == ":forget":
            say("forget everything")
        elif low == ":categories":
            say("what categories do you list?")
        elif low.startswith((":good", ":bad")):
            parts = low.split()
            sess = truly.store.get(truly._default_session)
            ids = sess.last_results if sess else []
            try:
                lid = ids[int(parts[1]) - 1]
                ok = truly.feedback(truly._default_session, lid, parts[0] == ":good",
                                    "other")
                print("Thanks, feedback recorded anonymously." if ok else "Couldn't record that.")
            except (IndexError, ValueError):
                print("Usage: :good N or :bad N (N = result number from the last answer)")
        elif low == ":refresh":
            try:
                loaded = load(True)
                truly = build(loaded.snapshot)
                print(f"Refreshed ({loaded.source}): {len(loaded.snapshot.listings)} providers.")
                for note in loaded.notes:
                    print(f"Note: {note}")
            except DirectoryUnavailable as e:
                print(f"Error: {e}")
        else:
            say(q)
    del last_ids


if __name__ == "__main__":
    raise SystemExit(main())
