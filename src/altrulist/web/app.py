"""Framework-free request handler for the Truly web app (unit-testable without sockets).

Security model (see docs/WEB.md):
- No cookies for chat. The session id (256-bit, unguessable) travels in the JSON body, so there is
  nothing for a cross-site page to ride on; POSTs also require Content-Type: application/json and
  an allowed Origin.
- Per-IP request/session-creation rate limits sit in front of the engine's per-session limits.
- Every response carries a strict CSP, nosniff and no-store; the widget only ever uses textContent.
- Admin is loopback-only, token-protected (HttpOnly SameSite=Strict cookie) and never CORS-enabled.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import json
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from altrulist.accounts import KINDS, AccountError, AccountStore, sso
from altrulist.admin import truly_dashboard
from altrulist.common import Settings
from altrulist.directory.changes import parse_webhook
from altrulist.truly import Truly
from altrulist.truly import rfp as rfpmod
from altrulist.truly.applications import ApplicationError, VerificationApplications
from altrulist.truly.insights import shared_intelligence, vendor_data_quality
from altrulist.truly.session import SESSION_ID_RE

from .branding import Branding
from .cards import reply_payload

STATIC_DIR = Path(__file__).parent / "static"
LOOPBACK = {"127.0.0.1", "::1", "localhost"}

CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
       "img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
}
WEBHOOK_TOLERANCE_S = 300
WEBHOOK_MAX_BODY = 64 * 1024
CONTENT_KINDS = ("listing.upsert", "listing.unpublish", "listing.delete", "review.upsert",
                 "review.delete")
STATIC_ROUTES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/chat": ("chat.html", "text/html; charset=utf-8"),
    "/truly": ("chat.html", "text/html; charset=utf-8"),
    "/logos.css": ("logos.css", "text/css; charset=utf-8"),
    "/logos": ("logos.html", "text/html; charset=utf-8"),
    "/vendor-demo": ("vendor-demo.html", "text/html; charset=utf-8"),
    "/truly-logo.svg": ("truly-logo.svg", "image/svg+xml"),
    "/truly-logo-a.svg": ("truly-logo-a.svg", "image/svg+xml"),
    "/truly-logo-b.svg": ("truly-logo-b.svg", "image/svg+xml"),
    "/truly-logo-c.svg": ("truly-logo-c.svg", "image/svg+xml"),
    "/verify": ("verify.html", "text/html; charset=utf-8"),
    "/verify.js": ("verify.js", "text/javascript; charset=utf-8"),
    "/verify.css": ("verify.css", "text/css; charset=utf-8"),
    "/admin": ("admin.html", "text/html; charset=utf-8"),
    "/widget.js": ("widget.js", "text/javascript; charset=utf-8"),
    "/widget.css": ("widget.css", "text/css; charset=utf-8"),
    "/admin.js": ("admin.js", "text/javascript; charset=utf-8"),
    "/admin.css": ("admin.css", "text/css; charset=utf-8"),
    "/favicon.ico": ("", "image/x-icon"),
}


@dataclass
class Response:
    status: int
    headers: dict[str, str]
    body: bytes


@dataclass
class WebConfig:
    allowed_origins: tuple[str, ...] = ()  # origins allowed to embed the widget (CORS)
    admin_token: str = ""  # generated if empty
    # Remote admin (production). OFF by default: admin stays loopback-only. When on it additionally
    # requires an explicit long token, HTTPS (from a trusted proxy), an optional IP allow-list and
    # lock-out after repeated failures.
    admin_remote: bool = False
    admin_allowed_ips: tuple[str, ...] = ()
    trust_proxy: bool = False  # take client IP / scheme from X-Forwarded-* (only behind your own proxy)
    admin_max_failures: int = 5
    admin_lockout_s: float = 900.0
    signin_url: str = ""  # the existing WordPress login page (shown to signed-out visitors)
    dev_accounts: bool = False  # local-only sign-in by email (never in production)
    max_body_bytes: int = 8 * 1024
    ip_requests_per_min: int = 90
    ip_sessions_per_min: int = 10
    max_tracked_ips: int = 5000
    branding: Branding = field(default_factory=Branding)
    demo_notice: str = "Local demo: AI text is simulated; provider data is from the AltruList directory."
    static_dir: Path = STATIC_DIR


class _IpLimiter:
    def __init__(self, per_min: int, max_ips: int, clock: Callable[[], float]) -> None:
        self.per_min, self.max_ips, self.clock = per_min, max_ips, clock
        self.hits: dict[str, deque[float]] = {}

    def allow(self, ip: str) -> bool:
        now = self.clock()
        if len(self.hits) >= self.max_ips and ip not in self.hits:
            for k in [k for k, q in self.hits.items() if not q or now - q[-1] > 60]:
                del self.hits[k]
            if len(self.hits) >= self.max_ips:
                return False  # fail closed under a flood of distinct addresses
        q = self.hits.setdefault(ip, deque())
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= self.per_min:
            return False
        q.append(now)
        return True


def _json(status: int, data: object, extra: Mapping[str, str] | None = None) -> Response:
    h = {**SECURITY_HEADERS, "Content-Type": "application/json; charset=utf-8", **(extra or {})}
    return Response(status, h, json.dumps(data, ensure_ascii=False).encode("utf-8"))


def _err(status: int, code: str, message: str, extra: Mapping[str, str] | None = None) -> Response:
    return _json(status, {"error": code, "message": message}, extra)


class WebApp:
    def __init__(self, truly: Truly, settings: Settings, config: WebConfig | None = None, *,
                 sync_log: object | None = None, usage: object | None = None,
                 rebuild: Callable[[], Truly] | None = None,
                 directory_info: Callable[[], dict[str, object]] | None = None,
                 processor: Any = None, engine_factory: Callable[[Any], Truly] | None = None,
                 actions: Mapping[str, Callable[[], dict[str, object]]] | None = None,
                 extra_summary: Callable[[], dict[str, object]] | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self.truly = truly
        self.settings = settings
        self.config = config or WebConfig()
        self.admin_token = self.config.admin_token or secrets.token_urlsafe(24)
        self.sync_log, self.usage = sync_log, usage
        self.rebuild = rebuild
        self.processor, self.engine_factory = processor, engine_factory
        self.actions = dict(actions or {})  # named admin operations (sync, page check, ...)
        self.extra_summary = extra_summary
        self.directory_info = directory_info or (dict)
        self.clock = clock
        self.paused = False
        self.ai_note = "MOCK AI, no paid calls"
        self._https = False
        self._admin_fails: dict[str, list[float]] = {}
        self.scheduler: Any = None
        self._sso_guard = sso.ReplayGuard(clock)
        self.advantage = 0.0
        self.admin_audit: Any = None  # hash-chained AuditLog of administrator actions (no content)
        self.applications: VerificationApplications | None = None
        self.accounts: AccountStore | None = None  # set by the server when accounts are enabled
        self.research: Any = None  # ResearchStack (set by the server); None = directory-only Truly
        self.scheduler_running = False
        self.lock = threading.Lock()  # the engine is not thread-safe; replies take milliseconds
        self.stats = {"sessions": 0, "chat": 0, "rate_limited": 0, "bad_origin": 0,
                      "bad_request": 0, "errors": 0, "webhooks_ok": 0, "webhooks_rejected": 0}
        self._req_limit = _IpLimiter(self.config.ip_requests_per_min,
                                     self.config.max_tracked_ips, clock)
        self._sess_limit = _IpLimiter(self.config.ip_sessions_per_min,
                                      self.config.max_tracked_ips, clock)

    # ------------------------------------------------------------------ entry point
    def handle(self, method: str, target: str, headers: Mapping[str, str], body: bytes,
               client_ip: str) -> Response:
        h = {k.lower(): v for k, v in headers.items()}
        path, _, query = target.partition("?")
        method = method.upper()
        self._https = False
        if self.config.trust_proxy:
            fwd = [x.strip() for x in h.get("x-forwarded-for", "").split(",") if x.strip()]
            client_ip = fwd[-1] if fwd else client_ip  # the hop our own proxy appended
            self._https = h.get("x-forwarded-proto", "").lower() == "https"
        try:
            if path in STATIC_ROUTES and method in {"GET", "HEAD"}:
                return self._static(path, query, h, client_ip)
            if path == "/healthz" and method == "GET":
                return _json(200, {"ok": True})
            if path.startswith("/api/"):
                return self._api(method, path, h, body, client_ip)
            return _err(404, "not_found", "Not found.")
        except Exception as e:  # noqa: BLE001 - never leak internals or user text
            self.stats["errors"] += 1
            return _err(500, "internal", "Something went wrong on our side. Please try again.",
                        {"X-Error-Type": type(e).__name__})

    # ------------------------------------------------------------------ static
    def _static(self, path: str, query: str, h: dict[str, str], ip: str) -> Response:
        name, ctype = STATIC_ROUTES[path]
        headers = {**SECURITY_HEADERS, "Content-Type": ctype}
        if path == "/admin":
            if not self._admin_origin_ok(ip):
                return _err(403, "forbidden", "Admin isn't available from here.")
            tok = dict(p.split("=", 1) for p in query.split("&") if "=" in p).get("token", "")
            if tok:
                if not self._token_ok(tok, ip):
                    return _err(403, "forbidden", "Invalid admin token.")
                headers.update({"Location": "/admin", "Set-Cookie": self._cookie()})
                return Response(302, headers, b"")
            if not self._admin_ok(h, ip):
                return _err(401, "unauthorized", "Open the admin URL printed in the terminal "
                            "(it includes a one-time token).")
        if not name:
            return Response(204, headers, b"")
        data = (self.config.static_dir / name).read_bytes()
        return Response(200, headers, data)

    def _session_cookie_value(self) -> str:
        # the cookie holds a derived value, never the admin token itself
        return hmac.new(self.admin_token.encode(), b"truly-admin-session", "sha256").hexdigest()

    def _cookie(self) -> str:
        secure = "; Secure" if self._https else ""
        return f"truly_admin={self._session_cookie_value()}; HttpOnly; SameSite=Strict; Path=/{secure}"

    def _admin_origin_ok(self, ip: str) -> bool:
        if ip in LOOPBACK:
            return True
        c = self.config
        return (c.admin_remote and len(self.admin_token) >= 32 and bool(c.admin_token) and self._https
                and (not c.admin_allowed_ips or ip in c.admin_allowed_ips))

    def _locked_out(self, ip: str) -> bool:
        now = self.clock()
        fails = [x for x in self._admin_fails.get(ip, []) if now - x < self.config.admin_lockout_s]
        self._admin_fails[ip] = fails
        return len(fails) >= self.config.admin_max_failures

    def _token_ok(self, tok: str, ip: str) -> bool:
        if self._locked_out(ip):
            return False
        ok = bool(tok) and hmac.compare_digest(tok, self.admin_token)
        if not ok:
            self._admin_fails.setdefault(ip, []).append(self.clock())
            if len(self._admin_fails) > self.config.max_tracked_ips:
                self._admin_fails.pop(next(iter(self._admin_fails)))
        return ok

    def _admin_ok(self, h: dict[str, str], ip: str) -> bool:
        if not self._admin_origin_ok(ip) or self._locked_out(ip):
            return False
        cookies = dict(c.strip().split("=", 1) for c in h.get("cookie", "").split(";") if "=" in c)
        ck = cookies.get("truly_admin", "")
        if ck and hmac.compare_digest(ck, self._session_cookie_value()):
            return True
        return self._token_ok(h.get("x-admin-token", ""), ip)

    # ------------------------------------------------------------------ api
    def _origin_ok(self, h: dict[str, str]) -> tuple[bool, str]:
        origin = h.get("origin", "")
        if not origin:
            return True, ""  # same-origin navigations and non-browser clients send none
        host = h.get("host", "")
        if origin in (f"http://{host}", f"https://{host}"):
            return True, ""
        if origin in self.config.allowed_origins:
            return True, origin
        return False, ""

    def _api(self, method: str, path: str, h: dict[str, str], body: bytes, ip: str) -> Response:
        is_admin = path.startswith("/api/admin/")
        ok, cors_origin = self._origin_ok(h)
        if is_admin and cors_origin:
            ok = False  # admin is same-origin only, never CORS-enabled (account APIs use bearer tokens, not cookies)
        if not ok:
            self.stats["bad_origin"] += 1
            return _err(403, "bad_origin", "This site isn't allowed to use Truly.")
        cors = ({"Access-Control-Allow-Origin": cors_origin, "Vary": "Origin"}
                if cors_origin else {})
        if method == "OPTIONS":
            return Response(204, {**SECURITY_HEADERS, **cors,
                                  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                                  "Access-Control-Allow-Headers": "Content-Type, Authorization",
                                  "Access-Control-Max-Age": "600"}, b"")
        if not self._req_limit.allow(ip):
            self.stats["rate_limited"] += 1
            return _err(429, "rate_limited", "Too many requests. Please wait a moment.",
                        {**cors, "Retry-After": "30"})
        if path == "/api/webhooks/wordpress" and method == "POST":
            return self._webhook(h, body)
        if is_admin:
            if not self._admin_ok(h, ip):
                return _err(401, "unauthorized", "Admin login required.")
            return self._admin_api(method, path, h, body)
        if path == "/api/config" and method == "GET":
            return _json(200, self._public_config(), cors)
        if method != "POST":
            return _err(405, "method_not_allowed", "Method not allowed.", cors)
        data, problem = self._read_json(h, body)
        if problem:
            self.stats["bad_request"] += 1
            return problem
        if self.paused:
            return _err(503, "paused", "Truly is temporarily unavailable. Please try again "
                        "later.", cors)
        if path.startswith("/api/account/"):
            return self._account_api(path, h, data)
        if path.startswith("/api/verification/"):
            return self._verification_public(path, data, cors)
        if path == "/api/session":
            if not self._sess_limit.allow(ip):
                self.stats["rate_limited"] += 1
                return _err(429, "rate_limited", "Too many new conversations. Please wait a "
                            "moment.", {**cors, "Retry-After": "60"})
            b = self.config.branding
            lid = data.get("listing_id")
            with self.lock:
                sid = self.truly.start_session()
                ctx = self.truly.set_listing_context(sid, lid) if (
                    isinstance(lid, int) and not isinstance(lid, bool)) else None
            self.stats["sessions"] += 1
            out = {"session_id": sid, "welcome": b.welcome, "suggestions": list(b.suggestions),
                   "idle_minutes": int(self.truly.store.config.idle_ttl_s // 60)}
            if ctx:  # a vendor-page "Ask Truly" button: talk about that listing right away
                out.update(ctx)
            return _json(200, out, cors)
        sid = data.get("session_id")
        if not isinstance(sid, str) or not SESSION_ID_RE.match(sid):
            self.stats["bad_request"] += 1
            return _err(400, "bad_session", "Missing or malformed session.", cors)
        if path == "/api/chat":
            msg = data.get("message")
            if not isinstance(msg, str):
                self.stats["bad_request"] += 1
                return _err(400, "bad_message", "Message must be text.", cors)
            with self.lock:
                reply = self.truly.handle(sid, msg)
            self.stats["chat"] += 1
            self._autosave_history(h, sid)
            return _json(200, self._decorate(reply_payload(reply)), cors)
        if path == "/api/rfp":  # download the customer's own draft (never sent anywhere)
            fmt = data.get("format") if data.get("format") in ("md", "html", "txt", "pdf", "docx") else "md"
            with self.lock:
                s = self.truly.store.get(sid)
                r = s.rfp if s is not None else None
                if r is None:
                    doc: str | bytes = ""
                elif fmt in ("pdf", "docx"):
                    doc = rfpmod.render_binary(r, fmt)
                else:
                    doc = rfpmod.render(r, fmt)
            if not doc:
                return _err(404, "no_rfp", "There is no RFP draft in this conversation yet.", cors)
            if isinstance(doc, bytes):
                return _json(200, {"filename": f"AltruList-RFP.{fmt}", "format": fmt, "encoding": "base64",
                                   "content": base64.b64encode(doc).decode()}, cors)
            return _json(200, {"filename": f"AltruList-RFP.{fmt}", "format": fmt, "content": doc}, cors)
        if path == "/api/rfp/get":  # editable preview
            with self.lock:
                s = self.truly.store.get(sid)
                r = s.rfp if s is not None else None
                if r is None:
                    return _err(404, "no_rfp", "There is no RFP draft in this conversation yet.", cors)
                return _json(200, {"title": r.title, "fields": dict(r.fields),
                                   "steps": [{"key": k, "label": lbl} for k, lbl, _ in rfpmod.STEPS]}, cors)
        if path == "/api/rfp/update":  # edit fields directly from the preview form
            fields = data.get("fields")
            if not isinstance(fields, dict) or not all(
                    k in rfpmod.KEYS and isinstance(v, str) for k, v in fields.items()):
                return _err(400, "bad_fields", "Invalid RFP fields.", cors)
            with self.lock:
                s = self.truly.store.get(sid)
                if s is None or s.rfp is None:
                    return _err(404, "no_rfp", "There is no RFP draft in this conversation yet.", cors)
                for k, v in fields.items():
                    if v.strip():
                        s.rfp.fields[k] = v.strip()[:1500]
                        s.rfp.skipped.discard(k)
                    else:
                        s.rfp.fields.pop(k, None)
            return _json(200, {"updated": True}, cors)
        if path == "/api/feedback":
            lid, helpful = data.get("listing_id"), data.get("helpful")
            if not (isinstance(lid, int) and not isinstance(lid, bool)
                    and isinstance(helpful, bool)):
                return _err(400, "bad_feedback", "Invalid feedback.", cors)
            with self.lock:
                done = self.truly.feedback(sid, lid, helpful)
            return _json(200 if done else 404, {"recorded": done}, cors)
        if path == "/api/reset":  # forget what Truly remembers, keep the chat open
            with self.lock:
                s = self.truly.store.get(sid)
                if s is not None:
                    s.forget()
            return _json(200, {"reset": s is not None}, cors)
        if path == "/api/end":  # privacy: delete the session entirely
            with self.lock:
                done = self.truly.end_session(sid)
            return _json(200, {"deleted": done}, cors)
        return _err(404, "not_found", "Not found.", cors)

    def _listing(self, lid: object) -> Any:
        return next((x for x in self.truly.index.snapshot.listings if x.id == lid), None)

    def _page_text(self) -> Any:
        """Evidence-page text for identity checks via the same safe fetcher as research (or None)."""
        st = self.research
        fetcher = getattr(getattr(st, "service", None), "fetcher", None)
        if fetcher is None or not st.gate()[0]:
            return None

        def run(url: str) -> str | None:
            return fetcher.fetch(url).text
        return run

    def _verification_public(self, path: str, data: dict[str, Any], cors: dict[str, str]) -> Response:
        apps = self.applications
        if apps is None:
            return _err(404, "disabled", "Verification applications aren't open yet.", cors)
        if path == "/api/verification/lookup":  # find your listing by name
            q = str(data.get("q", "")).strip().lower()[:60]
            hits = [x for x in self.truly.index.snapshot.listings if len(q) >= 3 and q in x.name.lower()][:8]
            return _json(200, {"matches": [{"id": x.id, "name": x.name, "location": x.location} for x in hits]}, cors)
        if path == "/api/verification/status":
            return _json(200, apps.public(data.get("listing_id") if isinstance(data.get("listing_id"), int) else -1), cors)
        if path == "/api/verification/apply":
            known = {x.id for x in self.truly.index.snapshot.listings}
            lst = self._listing(data.get("listing_id"))
            try:
                a = apps.submit(data.get("listing_id"), data.get("email"), data.get("items"), known,
                                website=getattr(lst, "website", "") or "", name=getattr(lst, "name", "") or "",
                                page_text=None)  # evidence pages are fetched only when a reviewer asks
            except ApplicationError as e:
                return _err(400, "bad_application", str(e), cors)
            return _json(200, {"received": True, "application_id": a.id,
                               "message": "Thank you. A person at AltruList will review your evidence. "
                                          "Verification is never automatic and cannot be purchased."}, cors)
        return _err(404, "not_found", "Not found.", cors)

    def _verification_admin(self, data: dict[str, Any]) -> Response:
        apps = self.applications
        if apps is None:
            return _err(400, "unavailable", "Verification applications aren't configured.")
        op, reviewer = str(data.get("op", "list")), str(data.get("reviewer", "")).strip()[:60]
        aid = str(data.get("id", ""))
        try:
            if op == "list":
                def view(a: Any) -> dict[str, Any]:
                    d = asdict(a)
                    d["name"] = getattr(self._listing(a.listing_id), "name", "(removed listing)")
                    d["effective_status"] = apps.effective_status(a)
                    return d
                return _json(200, {"pending": [view(a) for a in apps.pending()],
                                   "current": [view(a) for a in apps.items if apps.effective_status(a) == "approved"],
                                   "recent": [view(a) for a in apps.items if a.status in ("rejected", "revoked", "superseded")][-20:],
                                   "expiring": [a.id for a in apps.expiring()], "summary": apps.summary(),
                                   "advantage": self.truly.verified_advantage})
            if op == "advantage":
                from altrulist.truly.verification import clamp_advantage
                v = data.get("value")
                if isinstance(v, bool) or not isinstance(v, (int, float)):
                    return _err(400, "bad_value", "Advantage must be a number between 0 and 0.10.")
                self.advantage = clamp_advantage(v)
                self.truly.verified_advantage = self.advantage
                return _json(200, {"advantage": self.advantage})
            if op == "approve":
                ok = apps.approve(aid, reviewer, evidence_checked=data.get("evidence_checked") is True,
                                  identity_note=str(data.get("identity_note", "")))
            elif op == "reject":
                ok = apps.reject(aid, reviewer, str(data.get("note", "")))
            elif op == "revoke":
                ok = apps.revoke(int(data.get("listing_id", -1)), reviewer, str(data.get("reason", "")))
            elif op == "recheck":
                a = next((x for x in apps.items if x.id == aid), None)
                lst = self._listing(a.listing_id) if a else None
                ok = bool(a and lst and apps.recheck_identity(aid, lst.website or "", lst.name, self._page_text()))
            else:
                return _err(400, "bad_request", "Unknown operation.")
        except (ApplicationError, ValueError) as e:
            return _err(400, "bad_request", str(e))
        return _json(200 if ok else 404, {"ok": ok})

    def _decorate(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Add public verification indicators to result cards (live, so expiry/revocation apply at once)."""
        badges = self.truly.badges
        for c in payload.get("cards", []) or []:
            b = badges.get(c.get("id"))
            if b:
                pub = self.applications.public(c["id"]) if self.applications else {}
                c["verified"] = {"label": b.label, "until": pub.get("until", ""),
                                 "items": [{"field": i.field.replace("_", " "), "value": i.value, "source_url": i.source_url}
                                           for i in b.items][:6]}
        return payload

    def _labels(self, data: dict[str, Any]) -> dict[str, Any]:
        """Public directory names/links for ids stored in a saved item (resolved fresh each time)."""
        by_id = {x.id: x for x in self.truly.index.snapshot.listings}
        ids: list[int] = []
        for k in ("listing_id", "listing_ids", "focus_id", "discussed", "shown"):
            v = data.get(k)
            ids += [v] if isinstance(v, int) else (v if isinstance(v, list) else [])
        seen = [i for i in dict.fromkeys(ids) if isinstance(i, int) and i in by_id][:8]
        return {"providers": [{"id": i, "name": by_id[i].name, "url": by_id[i].url} for i in seen],
                "removed": any(isinstance(i, int) and i not in by_id for i in ids)}

    def _autosave_history(self, h: dict[str, str], sid: str) -> None:
        """Save the conversation snapshot to the signed-in customer's history, only if they opted in."""
        store, auth = self.accounts, h.get("authorization", "")
        if store is None or not auth.lower().startswith("bearer "):
            return
        aid = store.verify_token(auth[7:].strip())
        if aid is None or not store.get_profile(aid)["prefs"].get("save_history"):
            return
        with self.lock:
            state = self.truly.export_state(sid)
        if state:
            store.upsert_conversation(aid, hashlib.sha256(sid.encode()).hexdigest()[:16], state)

    def _account_api(self, path: str, h: dict[str, str], data: dict[str, Any]) -> Response:
        """Saved providers/comparisons/research/RFPs/conversations for a signed-in nonprofit."""
        store = self.accounts
        if store is None:
            return _err(404, "accounts_disabled", "Accounts aren't enabled on this server.")
        if path == "/api/account/register":
            if self.settings.env == "production" or not self.config.dev_accounts:
                return _err(403, "registration_disabled", "Sign-in isn't available yet.")
            try:
                aid = store.register(str(data.get("email", "")))
            except AccountError as e:
                return _err(400, "bad_email", str(e))
            return _json(200, {"token": store.issue_token(aid)})
        if path == "/api/account/sso":  # exchange a WordPress-signed token for a Truly account token
            secret = self.settings.wp_sso_secret
            try:
                ident = sso.verify(str(data.get("token", "")), secret, guard=self._sso_guard)
            except sso.SSOError as e:
                return _err(401, "sso_failed", str(e))
            aid = store.register_external(ident.sub, ident.role, ident.name)
            return _json(200, {"token": store.issue_token(aid), **store.get_profile(aid)})
        auth = h.get("authorization", "")
        aid = store.verify_token(auth[7:].strip()) if auth.lower().startswith("bearer ") else None
        if aid is None:
            return _err(401, "unauthorized", "Please sign in.")
        try:
            if path == "/api/account/list":
                kind = data.get("kind") if data.get("kind") in KINDS else None
                return _json(200, {"items": [{"id": i.id, "kind": i.kind, "created": i.created,
                                              "data": i.data, "labels": self._labels(i.data)}
                                             for i in store.list(aid, kind)]})
            if path == "/api/account/delete":
                return _json(200, {"deleted": store.delete(aid, str(data.get("item_id", "")))})
            if path == "/api/account/profile":
                if "profile" in data or "prefs" in data:
                    return _json(200, store.set_profile(aid, data.get("profile"), data.get("prefs")))
                return _json(200, store.get_profile(aid))
            if path == "/api/account/export":
                return _json(200, store.export(aid))
            if path == "/api/account/erase":
                return _json(200, {"erased": store.erase(aid)})
            sid = data.get("session_id")
            if not isinstance(sid, str) or not SESSION_ID_RE.match(sid):
                return _err(400, "bad_session", "Missing or malformed session.")
            if path == "/api/account/restore":
                item = next((i for i in store.list(aid) if i.id == data.get("item_id")
                             and i.kind in ("conversation", "rfp")), None)
                state = None if item is None else (item.data if item.kind == "conversation" else {"rfp": item.data})
                with self.lock:
                    ok = state is not None and self.truly.restore_state(sid, state)
                return _json(200 if ok else 404, {"restored": ok})
            if path == "/api/account/save":
                kind = data.get("kind")
                with self.lock:
                    state = self.truly.export_state(sid)
                    known = {x.id for x in self.truly.index.snapshot.listings}
                if state is None:
                    return _err(404, "no_session", "That conversation has ended.")
                lid = data.get("listing_id")
                if kind == "provider":
                    if not (isinstance(lid, int) and not isinstance(lid, bool) and lid in known):
                        return _err(400, "bad_listing", "Unknown provider.")
                    payload: dict[str, Any] = {"listing_id": lid}
                elif kind == "comparison":
                    comps = state["comparisons"]
                    if not comps:
                        return _err(404, "nothing_to_save", "There's no comparison in this conversation yet.")
                    payload = {"listing_ids": comps[-1], "needs_text": state["needs_text"]}  # type: ignore[index]
                elif kind == "research":
                    f = state["focus_id"]
                    if f is None:
                        return _err(404, "nothing_to_save", "No company is being discussed yet.")
                    payload = {"listing_id": f, "needs_text": state["needs_text"]}
                elif kind == "rfp":
                    if not state["rfp"]:
                        return _err(404, "nothing_to_save", "There's no RFP draft yet.")
                    payload = dict(state["rfp"])  # type: ignore[arg-type]
                elif kind == "conversation":
                    payload = state
                else:
                    return _err(400, "bad_kind", "Unknown item type.")
                it = store.save(aid, str(kind), payload)
                return _json(200, {"saved": True, "item_id": it.id})
        except AccountError as e:
            return _err(400, "account_error", str(e))
        return _err(404, "not_found", "Not found.")

    def _read_json(self, h: dict[str, str], body: bytes) -> tuple[dict[str, Any], Response | None]:
        if h.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            return {}, _err(415, "bad_content_type", "Content-Type must be application/json.")
        if len(body) > self.config.max_body_bytes:
            return {}, _err(413, "too_large", "Request too large.")
        try:
            data = json.loads(body.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            return {}, _err(400, "bad_json", "Invalid JSON.")
        if not isinstance(data, dict):
            return {}, _err(400, "bad_json", "Invalid JSON.")
        return data, None

    def _public_config(self) -> dict[str, object]:
        info = self.directory_info()
        return {"branding": self.config.branding.public(), "demo_notice": self.config.demo_notice,
                "account": {"enabled": self.accounts is not None,
                            "sso": bool(self.settings.wp_sso_secret), "dev": self.config.dev_accounts
                            and self.settings.env != "production", "signin_url": self.config.signin_url},
                "directory": {k: info[k] for k in ("providers", "categories") if k in info},
                "privacy": ("Your messages are not stored. Truly remembers what you tell it "
                            "(service, place, budget) only in memory for this conversation, "
                            "and forgets it after 30 minutes of inactivity or when you reset. "
                            "Anonymous counts (never your words) help AltruList find "
                            "services to add.")}

    # ------------------------------------------------------------------ change notifications
    def apply_snapshot(self, snapshot: Any) -> None:
        """Swap in an engine over fresh data (sessions and anonymous events are kept)."""
        if self.engine_factory is not None:
            self.truly = self.engine_factory(snapshot)
            self.truly.verified_advantage = self.advantage

    def _webhook(self, h: dict[str, str], body: bytes) -> Response:
        """Signed change notification from WordPress. Secret and processor must be configured."""
        secret = self.settings.wp_webhook_secret
        if not secret or self.processor is None:
            return _err(503, "webhook_disabled", "Change notifications are not configured.")
        if len(body) > WEBHOOK_MAX_BODY:
            self.stats["webhooks_rejected"] += 1
            return _err(413, "too_large", "Request too large.")
        ts = h.get("x-altrulist-timestamp", "")
        sig = h.get("x-altrulist-signature", "").removeprefix("sha256=")
        expected = hmac.new(secret.encode(), ts.encode() + b"." + body, "sha256").hexdigest()
        fresh = ts.isdigit() and abs(self.clock() - int(ts)) <= WEBHOOK_TOLERANCE_S
        if not (fresh and sig and hmac.compare_digest(sig, expected)):
            self.stats["webhooks_rejected"] += 1
            return _err(401, "bad_signature", "Invalid signature.")
        try:
            data = json.loads(body.decode("utf-8"))
            ev = parse_webhook(data)
        except (ValueError, UnicodeDecodeError, KeyError, TypeError):
            self.stats["webhooks_rejected"] += 1
            return _err(400, "bad_event", "Malformed event.")
        with self.lock:
            out = self.processor.process_all([ev])[0]
            if out.changed and ev.kind in CONTENT_KINDS:
                self.apply_snapshot(self.processor.snapshot)
        self.stats["webhooks_ok"] += 1
        return _json(503 if out.status == "failed" else 202, {"status": out.status})

    # ------------------------------------------------------------------ admin
    def _admin_api(self, method: str, path: str, h: dict[str, str], body: bytes) -> Response:
        res = self._admin_api_inner(method, path, h, body)
        if method == "POST" and self.admin_audit is not None:  # every admin action leaves a tamper-evident trace
            op = ""
            with contextlib.suppress(ValueError, AttributeError, UnicodeDecodeError):
                op = str(json.loads(body.decode("utf-8")).get("op", ""))[:24]
            self.admin_audit.record(secrets.token_hex(6), "admin.action", None,
                                    "ok" if res.status < 400 else f"http_{res.status}",
                                    f"{path.removeprefix('/api/admin/')[:30]} {op}".strip(), "admin")
        return res

    def _admin_api_inner(self, method: str, path: str, h: dict[str, str], body: bytes) -> Response:
        if path == "/api/admin/summary" and method == "GET":
            return _json(200, self.summary())
        if method != "POST":
            return _err(405, "method_not_allowed", "Method not allowed.")
        data, problem = self._read_json(h, body)
        if problem:
            return problem
        if path == "/api/admin/pause":
            self.paused = bool(data.get("paused"))
            return _json(200, {"paused": self.paused})
        if path == "/api/admin/action":
            fn = self.actions.get(str(data.get("name", "")))
            if fn is None:
                return _err(404, "unknown_action", "Unknown action.")
            try:
                with self.lock:
                    result = fn()
            except Exception as e:  # noqa: BLE001
                return _err(502, "action_failed", f"{type(e).__name__}: {str(e)[:150]}")
            if self.processor is not None:
                with self.lock:
                    self.apply_snapshot(self.processor.snapshot)
            return _json(200, {"done": True, "result": result})
        if path == "/api/admin/research":
            return self._research_admin(data)
        if path == "/api/admin/verification":
            return self._verification_admin(data)
        if path == "/api/admin/emergency":  # stop answering and disable any paid backend
            self.paused = True
            if self.research is not None:
                self.research.service.budget.enabled = False
            with self.lock:
                from altrulist.truly import MockLLM
                self.truly.llm = MockLLM()
            return _json(200, {"paused": True, "paid_backend_disabled": True})
        if path == "/api/admin/refresh":
            if self.rebuild is None:
                return _err(400, "unavailable", "Refresh isn't configured.")
            try:
                new = self.rebuild()
            except Exception as e:  # noqa: BLE001
                return _err(502, "refresh_failed", str(e)[:200] or "Refresh failed.")
            with self.lock:
                self.truly = new
            return _json(200, {"refreshed": True, "directory": self.directory_info()})
        return _err(404, "not_found", "Not found.")

    def _research_admin(self, data: dict[str, Any]) -> Response:
        """Dashboard controls: live research on/off, limits, and the vendor-update approval queue."""
        st = self.research
        if st is None:
            return _err(400, "unavailable", "No research layer is configured.")
        op = str(data.get("op", ""))
        budget = st.service.budget
        if op in ("enable", "disable"):
            budget.enabled = op == "enable"
            return _json(200, {"enabled": budget.enabled, "gate": list(st.gate())})
        if op == "limits":
            try:
                new = budget.limits.update(**{k: v for k, v in dict(data.get("limits", {})).items()
                                              if isinstance(v, (int, float)) and not isinstance(v, bool)})
            except (KeyError, ValueError, TypeError) as e:
                return _err(400, "bad_limits", f"Invalid limit: {str(e)[:80]}")
            return _json(200, {"limits": new})
        if op in ("approve", "reject"):
            reviewer = str(data.get("reviewer", "")).strip()[:60]
            pid = data.get("id")
            if not reviewer or not isinstance(pid, int):
                return _err(400, "bad_request", "A proposal id and a named reviewer are required.")
            ok = st.proposals.approve(pid, reviewer) if op == "approve" else st.proposals.reject(pid, reviewer)
            return _json(200 if ok else 404, {"ok": ok})
        if op == "proposals":
            return _json(200, {"pending": [i.to_dict() for i in st.proposals.pending()][:50],
                               "approved_change_list": st.proposals.owner_change_list()[:50]})
        return _err(400, "bad_request", "Unknown research operation.")

    def summary(self) -> dict[str, object]:
        with self.lock:
            truly = self.truly
            dash = truly_dashboard(self.settings, sync_log=self.sync_log, usage=self.usage,
                                   events=truly.events,
                                   category_counts=dict(truly.index.category_counts))
            active = len(truly.store)
        dash["web"] = {"active_sessions": active, **self.stats, "paused": self.paused,
                       "ai_backend": "mock" if not truly.llm.paid else "anthropic"}
        dash["directory"] = self.directory_info()
        kb = truly.kb
        dash["knowledge"] = {**kb.stats, "listings_with_facts": len(kb.facts),
                             "facts_total": sum(len(v) for v in kb.facts.values())}
        dash["data_quality"] = vendor_data_quality(truly.index.snapshot, kb)
        dash["shared_intelligence"] = shared_intelligence(truly.events, truly.index.snapshot, kb)
        dash["agents"] = {
            "truly": {"status": "paused" if self.paused else "running", "backend": dash["web"]["ai_backend"]},  # type: ignore[index]
            "letitia": {"status": "not implemented", "outbound_messaging": "disabled",
                        "note": "Research and outreach engines are scheduled for later phases."},
            "sync_scheduler": {"status": "running" if self.scheduler_running
                               else "off (start the server with --scheduler)"}}
        if self.extra_summary is not None:
            dash.update(self.extra_summary())
        return dash
