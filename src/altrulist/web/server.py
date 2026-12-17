"""Local server for the Truly web app.

    python -m altrulist.web            # then open http://127.0.0.1:8765/

Binds to loopback by default, uses the cached directory snapshot and the MOCK AI backend. No paid
API calls, no email, no writes to WordPress. The admin refresh button is the only network action
and works only when ALTRULIST_LIVE_INTEGRATIONS=true (read-only GETs of the public directory).
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from altrulist.accounts import AccountStore
from altrulist.admin import research_dashboard, sync_dashboard
from altrulist.common import load_settings
from altrulist.directory import DirectoryIndex, SnapshotCache, load_directory
from altrulist.directory.changes import AuditLog, ChangeLedger, ChangeProcessor
from altrulist.directory.pages import PageWatcher, urllib_page_fetch
from altrulist.directory.service import DirectoryUnavailable
from altrulist.directory.sync import (
    DEFAULT_SYNC_LOG,
    SyncLog,
    SyncReport,
    SyncScheduler,
    incremental_sync,
    sync_directory,
)
from altrulist.research.cache import invalidate_for_changes
from altrulist.research.factory import build_research
from altrulist.truly import EventLog, MockLLM, Truly
from altrulist.truly.applications import VerificationApplications
from altrulist.truly.events import DEFAULT_EVENT_LOG
from altrulist.truly.llm import DEFAULT_USAGE_LOG, UsageTracker
from altrulist.truly.session import SessionStore
from altrulist.truly.verification import badges_from_queue
from altrulist.wordpress import GeoDirClient

from .app import WebApp, WebConfig
from .branding import Branding

MAX_HEADER_BODY = 64 * 1024


def make_handler(app: WebApp) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "Truly"
        sys_version = ""
        timeout = 15  # seconds; drops slow or stalled clients

        def _serve(self) -> None:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length < 0 or length > app.config.max_body_bytes:
                body = b""
                if length > app.config.max_body_bytes:
                    self.send_response(413)
                    self.send_header("Connection", "close")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    self.wfile.flush()
                    self.close_connection = True
                    # Drain (a bounded amount of) the unread body before closing. Closing a socket with
                    # unread data makes Windows/TCP send a RST, which clients see as
                    # ConnectionAbortedError before they can read the 413.
                    remaining = min(length, 1 << 20)
                    while remaining > 0:
                        chunk = self.rfile.read(min(65536, remaining))
                        if not chunk:
                            break
                        remaining -= len(chunk)
                    return
            else:
                body = self.rfile.read(length) if length else b""
            res = app.handle(self.command, self.path, dict(self.headers), body,
                             self.client_address[0])
            self.send_response(res.status)
            for k, v in res.headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(res.body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(res.body)

        do_GET = do_POST = do_OPTIONS = do_HEAD = _serve

        def log_message(self, fmt: str, *args: object) -> None:  # request lines only, no bodies
            if "--verbose" in sys.argv:
                sys.stderr.write(f"{self.address_string()} {fmt % args}\n")

    return Handler


def build_app(*, cache_path: Path | None, live: bool, branding_file: str | None,
              allowed_origins: tuple[str, ...], no_log: bool, admin_token: str = "",
              scheduler: bool = False, ai: bool = False) -> WebApp:
    settings = load_settings()
    cache = SnapshotCache(cache_path) if cache_path else SnapshotCache()
    slog = SyncLog(DEFAULT_SYNC_LOG)

    def fetch():
        return GeoDirClient(settings).fetch_snapshot()

    loaded = load_directory(cache, fetch if live else None, log=slog)
    events = EventLog(None if no_log else DEFAULT_EVENT_LOG)
    store = SessionStore()
    state = {"snap": loaded.snapshot, "source": loaded.source}

    usage = UsageTracker(DEFAULT_USAGE_LOG)
    stack = build_research(settings, tracker=usage)

    llm: object = MockLLM()
    ai_note = "MOCK AI, no paid calls"
    if ai:  # opt-in: the real model, only if every paid-API gate and budget allows it
        try:
            from altrulist.truly.llm import AnthropicBackend
            llm = AnthropicBackend(settings, tracker=usage)
            ai_note = f"REAL AI ({settings.anthropic_model}), budget-guarded"
        except Exception as e:  # noqa: BLE001 - SafetyError/BudgetExceeded/ImportError: stay on the mock
            ai_note = f"MOCK AI (real AI requested but unavailable: {type(e).__name__})"

    apps = VerificationApplications(Path("data/local/verification_applications.json"), AuditLog())

    def make_truly(snap) -> Truly:
        t = _make_truly(snap)
        t.badge_sources = [lambda: badges_from_queue(stack.proposals), apps.badges]
        return t

    def _make_truly(snap) -> Truly:
        return Truly(DirectoryIndex(snap), llm, store=store, events=events,
                     max_llm_calls_per_session=settings.truly_max_llm_calls_per_session, clock=time.time,
                     research=stack.service, external_leads=stack.leads, research_gate=stack.gate)

    def info() -> dict[str, object]:
        snap = state["snap"]
        return {"providers": len(snap.listings), "categories": len(snap.categories),
                "data_age_hours": round((time.time() - snap.fetched_at) / 3600, 1),
                "source": state["source"]}

    def rebuild() -> Truly:
        if not settings.live_integrations:
            raise DirectoryUnavailable("Live integrations are off. Set "
                                       "ALTRULIST_LIVE_INTEGRATIONS=true to allow a read-only "
                                       "refresh of the public directory.")
        res = load_directory(cache, fetch, force_refresh=True, log=slog)
        state.update(snap=res.snapshot, source=res.source)
        return make_truly(res.snapshot)

    env = os.environ.get
    on = lambda k: env(k, "").strip().lower() in ("1", "true", "yes")
    demo = ("Truly is in testing: it uses a real AI model under a small spending cap; provider "
            "details come straight from the AltruList directory." if ai_note.startswith("REAL") else None)
    config = WebConfig(allowed_origins=allowed_origins, admin_token=admin_token or env("ALTRULIST_ADMIN_TOKEN", ""),
                       branding=Branding.load(branding_file), admin_remote=on("ALTRULIST_ADMIN_REMOTE"),
                       trust_proxy=on("ALTRULIST_TRUST_PROXY"), signin_url=env("ALTRULIST_SIGNIN_URL", ""),
                       admin_allowed_ips=tuple(x.strip() for x in env("ALTRULIST_ADMIN_ALLOWED_IPS", "").split(",") if x.strip()))
    ledger, audit = ChangeLedger(), AuditLog()
    processor = ChangeProcessor(cache, loaded.snapshot, ledger, audit, None)
    ledger.seed_from(loaded.snapshot) if not ledger.entities else None
    processor.on_listing_change = lambda old, new: invalidate_for_changes(stack.service.cache, old, new)
    pages = PageWatcher()

    def run_incremental() -> SyncReport:
        client = GeoDirClient(settings)
        processor.fetcher = client
        rep = incremental_sync(client, processor, slog)
        state.update(snap=processor.snapshot, source="incremental")
        return rep

    def run_full() -> SyncReport:
        client = GeoDirClient(settings)
        snap, rep = sync_directory(cache, client.fetch_snapshot, slog)
        if snap is not None and rep.status == "ok":
            invalidate_for_changes(stack.service.cache, processor.snapshot.listings, snap.listings)
            processor.snapshot = snap
            ledger.seed_from(snap)
            state.update(snap=snap, source="live")
        return rep

    def action(fn):
        def run() -> dict[str, object]:
            if not settings.live_integrations:
                raise DirectoryUnavailable("Live integrations are off "
                                           "(ALTRULIST_LIVE_INTEGRATIONS=true allows read-only GETs).")
            rep = fn()
            ledger.save()
            return {"status": rep.status, "added": len(rep.added), "updated": len(rep.updated),
                    "removed": len(rep.removed_or_unpublished), "error": rep.error}
        return run

    def check_pages() -> dict[str, object]:
        if not settings.live_integrations:
            raise DirectoryUnavailable("Live integrations are off.")
        rep = pages.check(urllib_page_fetch)
        ledger.meta["last_page_check"] = {"at": time.time(), "changed": len(rep.changed),
                                          "alerts": [a.__dict__ for a in rep.alerts],
                                          "errors": len(rep.errors)}
        ledger.save()
        return {"checked": rep.checked, "not_modified": rep.not_modified,
                "changed": len(rep.changed), "alerts": len(rep.alerts), "errors": len(rep.errors)}

    def extra() -> dict[str, object]:
        out = sync_dashboard(processor, ledger, audit, state["snap"])
        out.update(research_dashboard(stack, events, state["snap"]))
        return out

    app = WebApp(make_truly(loaded.snapshot), settings, config, sync_log=slog,
                 usage=usage, rebuild=rebuild, directory_info=info,
                 processor=processor, engine_factory=make_truly,
                 actions={"sync_incremental": action(run_incremental), "sync_full": action(run_full),
                          "check_pages": check_pages},
                 extra_summary=extra)
    if demo:
        app.config.demo_notice = demo
    app.research = stack
    app.ai_note = ai_note
    app.applications = apps
    app.admin_audit = AuditLog(Path("data/local/admin_audit.jsonl"))
    if os.environ.get("ALTRULIST_ACCOUNTS", "").strip().lower() in ("1", "true", "yes"):
        app.accounts = AccountStore("data/local/accounts.json", os.environ.get("ACCOUNT_TOKEN_SECRET", ""))
        app.config.dev_accounts = os.environ.get("ALTRULIST_DEV_ACCOUNTS", "").strip().lower() in ("1", "true", "yes")
    app.scheduler = SyncScheduler(ledger, run_incremental, run_full) if scheduler else None
    return app


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m altrulist.web", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1", help="bind address (default: loopback only)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--cache", type=Path, default=None)
    ap.add_argument("--live", action="store_true",
                    help="allow a read-only fetch if the cache is missing/stale "
                         "(needs ALTRULIST_LIVE_INTEGRATIONS=true)")
    ap.add_argument("--branding", default=None, help="path to a branding JSON file")
    ap.add_argument("--allow-origin", action="append", default=[],
                    help="origin allowed to embed the widget, e.g. https://staging.example.com")
    ap.add_argument("--scheduler", action="store_true",
                    help="run the 15-minute incremental + nightly full sync in the background "
                         "(read-only; needs ALTRULIST_LIVE_INTEGRATIONS=true)")
    ap.add_argument("--ai", action="store_true",
                    help="use the real Anthropic model (needs the paid-API gates, key and budgets in .env; "
                         "falls back to the mock if any is missing)")
    ap.add_argument("--no-log", action="store_true", help="do not write anonymous event logs")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args(argv)
    branding_file = args.branding or load_settings().truly_branding_file or None
    try:
        app = build_app(cache_path=args.cache, live=args.live, branding_file=branding_file,
                        allowed_origins=tuple(args.allow_origin), no_log=args.no_log,
                        scheduler=args.scheduler, ai=args.ai)
    except DirectoryUnavailable as e:
        print(f"Error: {e}\nRun: python -m altrulist.directory.sync (with "
              "ALTRULIST_LIVE_INTEGRATIONS=true) to create the cache.", file=sys.stderr)
        return 2
    stop = threading.Event()
    if args.scheduler and app.scheduler is not None:
        if not load_settings().live_integrations:
            print("Scheduler requested but ALTRULIST_LIVE_INTEGRATIONS is not true; not starting.")
        else:
            threading.Thread(target=app.scheduler.run_forever, args=(stop,), daemon=True).start()
            app.scheduler_running = True
            print("Background sync scheduler running (incremental every 15 min, full nightly).")
    server = ThreadingHTTPServer((args.host, args.port), make_handler(app))
    server.daemon_threads = True
    info = app.directory_info()
    base = f"http://{args.host}:{args.port}"
    print(f"Truly web app ({app.ai_note}): {info['providers']} providers, "
          f"{info['categories']} categories, data age {info['data_age_hours']}h")
    print(f"  Chat:  {base}/")
    print(f"  Admin: {base}/admin?token={app.admin_token}   (this computer only)")
    if args.host not in {"127.0.0.1", "localhost", "::1"}:
        print("WARNING: bound to a non-loopback address; do not expose this dev server publicly.")
    print("Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        stop.set()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
