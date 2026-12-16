"""Local command-line demo: describe a nonprofit's needs, get grounded vendor recommendations.

    python -m altrulist.truly                 # interactive; uses cache, refreshes if >24h old
    python -m altrulist.truly -q "grant writer in Ohio"
    python -m altrulist.truly --refresh       # force a (rate-limited, read-only) public fetch
    python -m altrulist.truly --cache-only    # never touch the network

Uses a MOCK AI backend: no Anthropic calls are made. Live fetching of the public directory
requires ALTRULIST_LIVE_INTEGRATIONS=true (env or .env).
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from altrulist.common import load_settings
from altrulist.directory import DirectoryIndex, SnapshotCache, load_directory
from altrulist.directory.service import DirectoryUnavailable
from altrulist.truly import MockLLM, Truly
from altrulist.wordpress import GeoDirClient

HELP = "Commands: :categories  :refresh  :help  :quit    (or just describe what you need)"


def _categories(index: DirectoryIndex) -> str:
    rows = sorted(index.category_counts.items())
    return "\n".join(f"  {n} ({c})" + ("  <- no providers yet" if c == 0 else "") for n, c in rows)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m altrulist.truly", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-q", "--query", help="answer one question and exit")
    ap.add_argument("--refresh", action="store_true", help="force refresh from the public API")
    ap.add_argument("--cache-only", action="store_true", help="never use the network")
    ap.add_argument("--cache", type=Path, default=None, help="snapshot file path")
    ap.add_argument("--limit", type=int, default=5, help="max vendors per answer")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

    settings = load_settings()
    cache = SnapshotCache(args.cache) if args.cache else SnapshotCache()

    def fetch():
        print("Fetching public directory data (read-only, ~10s between requests)...",
              file=sys.stderr)
        return GeoDirClient(settings).fetch_snapshot()

    def load(force: bool):
        return load_directory(cache, None if args.cache_only else fetch, force_refresh=force)

    try:
        loaded = load(args.refresh)
    except DirectoryUnavailable as e:
        print(f"Error: {e}\nTip: set ALTRULIST_LIVE_INTEGRATIONS=true to allow a read-only fetch "
              "of the public directory, or run with an existing cache.", file=sys.stderr)
        return 2
    for note in loaded.notes:
        print(f"Note: {note}", file=sys.stderr)
    snap = loaded.snapshot
    age_h = (time.time() - snap.fetched_at) / 3600
    print(f"Directory: {len(snap.listings)} providers, {len(snap.categories)} categories "
          f"(source: {loaded.source}, data age: {age_h:.1f}h). AI backend: MOCK.\n")

    index = DirectoryIndex(snap)
    truly = Truly(index, MockLLM(), limit=args.limit)

    def answer(q: str) -> None:
        r = truly.ask(q)
        print(f"\nTruly: {r.text}\n")
        if r.cards:
            print(r.cards + "\n")

    if args.query:
        answer(args.query)
        return 0
    print("Hi, I'm Truly. Tell me what your nonprofit needs. " + HELP)
    while True:
        try:
            q = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not q:
            continue
        if q in {":quit", ":q", "quit", "exit"}:
            return 0
        if q == ":help":
            print(HELP)
        elif q == ":categories":
            print(_categories(index))
        elif q == ":refresh":
            try:
                loaded = load(True)
                index = DirectoryIndex(loaded.snapshot)
                truly = Truly(index, MockLLM(), limit=args.limit)
                print(f"Refreshed ({loaded.source}): {len(loaded.snapshot.listings)} providers.")
                for note in loaded.notes:
                    print(f"Note: {note}")
            except DirectoryUnavailable as e:
                print(f"Error: {e}")
        else:
            answer(q)


if __name__ == "__main__":
    raise SystemExit(main())
