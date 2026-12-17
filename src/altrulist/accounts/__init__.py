"""Nonprofit accounts and saved items (local, file-backed, privacy-minimal).

What is stored, per account: an opaque id, the sign-in email (needed to identify the person and
nothing else), and saved items: providers (listing ids), comparisons (listing ids), research
(listing ids + topic labels, no fetched page text), RFP drafts (the customer's own field answers)
and conversation snapshots (the structured needs summary, not message text). Everything is the
customer's own data: exportable and erasable on request.

Identity is a pluggable boundary. The local `DevIdentity` registers an email and returns a signed
bearer token; it is disabled when ALTRULIST_ENV=production. Production sign-in (WordPress SSO or
an emailed link) needs sending email and is deliberately NOT built until the owner authorizes it
(see docs/ASSUMPTIONS.md).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

KINDS = ("provider", "comparison", "research", "rfp", "conversation")
MAX_ITEMS_PER_KIND = 100
MAX_FIELD_CHARS = 4000
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,24}$")
TOKEN_TTL_S = 30 * 24 * 3600


class AccountError(ValueError):
    pass


@dataclass(frozen=True)
class Item:
    id: str
    kind: str
    created: float
    data: dict[str, Any]


class AccountStore:
    def __init__(self, path: str | Path | None, secret: str = "", *,
                 clock: Callable[[], float] = time.time) -> None:
        self.path = Path(path) if path else None
        self._secret = (secret or secrets.token_hex(32)).encode()  # ephemeral secret = tokens die on restart
        self.clock = clock
        self._lock = threading.Lock()
        self._db: dict[str, Any] = {"accounts": {}, "items": {}}
        if self.path and self.path.exists():
            self._db = json.loads(self.path.read_text(encoding="utf-8"))

    # ---- persistence ----------------------------------------------------------------------
    def _save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self._db, f)
        os.replace(tmp, self.path)  # atomic: a crash never leaves a half-written file

    # ---- identity ---------------------------------------------------------------------------
    @staticmethod
    def _key(email: str) -> str:
        return hashlib.sha256(email.strip().lower().encode()).hexdigest()

    def register(self, email: str) -> str:
        """Create (or find) the account for an email; returns the account id."""
        if not isinstance(email, str) or not _EMAIL.match(email.strip()):
            raise AccountError("A valid email address is required.")
        k = self._key(email)
        with self._lock:
            for aid, a in self._db["accounts"].items():
                if a["key"] == k:
                    return aid
            aid = "acct_" + secrets.token_urlsafe(16)
            self._db["accounts"][aid] = {"key": k, "email": email.strip().lower(), "created": self.clock()}
            self._db["items"][aid] = []
            self._save()
            return aid

    def register_external(self, sub: str, role: str = "nonprofit", name: str = "") -> str:
        """Account for an identity proven by WordPress (opaque id only; no email is stored)."""
        k = "wp:" + hashlib.sha256(sub.encode()).hexdigest()
        with self._lock:
            for aid, a in self._db["accounts"].items():
                if a["key"] == k:
                    a["role"], a["name"] = role, name[:60]
                    self._save()
                    return aid
            aid = "acct_" + secrets.token_urlsafe(16)
            self._db["accounts"][aid] = {"key": k, "email": "", "created": self.clock(), "role": role,
                                         "name": name[:60], "profile": {}, "prefs": {"save_history": False}}
            self._db["items"][aid] = []
            self._save()
            return aid

    # ---- organization profile and preferences ------------------------------------------------
    PROFILE_FIELDS = {"org_name": 120, "org_type": 60, "cause": 80, "size": 20, "location": 80,
                      "budget_range": 40, "notes": 400}
    PREF_FIELDS = {"save_history", "share_anonymous_feedback"}

    def get_profile(self, account_id: str) -> dict[str, Any]:
        with self._lock:
            a = self._db["accounts"].get(account_id) or {}
            return {"profile": dict(a.get("profile", {})), "prefs": {"save_history": False, **a.get("prefs", {})},
                    "name": a.get("name", ""), "role": a.get("role", "")}

    def set_profile(self, account_id: str, profile: dict[str, Any] | None = None,
                    prefs: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._lock:
            a = self._db["accounts"].get(account_id)
            if a is None:
                raise AccountError("Unknown account.")
            if profile is not None:
                if not isinstance(profile, dict):
                    raise AccountError("Invalid profile.")
                cur = a.setdefault("profile", {})
                for k, v in profile.items():
                    if k not in self.PROFILE_FIELDS:
                        raise AccountError(f"Unknown profile field: {str(k)[:30]}")
                    s = str(v or "").strip()[: self.PROFILE_FIELDS[k]]
                    if s:
                        cur[k] = s
                    else:
                        cur.pop(k, None)
            if prefs is not None:
                if not isinstance(prefs, dict) or set(prefs) - self.PREF_FIELDS or not all(
                        isinstance(v, bool) for v in prefs.values()):
                    raise AccountError("Invalid preferences.")
                a.setdefault("prefs", {}).update(prefs)
            self._save()
        return self.get_profile(account_id)

    def upsert_conversation(self, account_id: str, session_hash: str, data: dict[str, Any]) -> None:
        """Keep ONE history entry per chat session (only called when the customer opted in)."""
        clean = _clean({**data, "session": session_hash})
        with self._lock:
            if account_id not in self._db["accounts"]:
                return
            items = self._db["items"][account_id]
            for i in items:
                if i["kind"] == "conversation" and i["data"].get("session") == session_hash:
                    i["data"], i["updated"] = clean, self.clock()
                    break
            else:
                if sum(1 for i in items if i["kind"] == "conversation") >= MAX_ITEMS_PER_KIND:
                    return
                items.append({"id": "it_" + secrets.token_urlsafe(9), "kind": "conversation",
                              "created": self.clock(), "data": clean})
            self._save()

    def issue_token(self, account_id: str) -> str:
        exp = int(self.clock() + TOKEN_TTL_S)
        body = f"{account_id}.{exp}"
        sig = hmac.new(self._secret, body.encode(), hashlib.sha256).hexdigest()[:32]
        return f"{body}.{sig}"

    def verify_token(self, token: str) -> str | None:
        try:
            aid, exp, sig = token.rsplit(".", 2)
            good = hmac.new(self._secret, f"{aid}.{exp}".encode(), hashlib.sha256).hexdigest()[:32]
            if not hmac.compare_digest(sig, good) or int(exp) < self.clock():
                return None
        except (ValueError, AttributeError):
            return None
        return aid if aid in self._db["accounts"] else None

    # ---- saved items ------------------------------------------------------------------------
    def save(self, account_id: str, kind: str, data: dict[str, Any]) -> Item:
        if kind not in KINDS:
            raise AccountError("Unknown item type.")
        clean = _clean(data)
        with self._lock:
            if account_id not in self._db["accounts"]:
                raise AccountError("Unknown account.")
            items = self._db["items"][account_id]
            if sum(1 for i in items if i["kind"] == kind) >= MAX_ITEMS_PER_KIND:
                raise AccountError(f"You've reached the limit of saved {kind} items; delete some first.")
            if kind in ("provider",):  # saving the same provider twice is a no-op
                for i in items:
                    if i["kind"] == kind and i["data"] == clean:
                        return Item(i["id"], kind, i["created"], i["data"])
            it = {"id": "it_" + secrets.token_urlsafe(9), "kind": kind, "created": self.clock(), "data": clean}
            items.append(it)
            self._save()
            return Item(it["id"], kind, it["created"], clean)

    def list(self, account_id: str, kind: str | None = None) -> list[Item]:
        with self._lock:
            return [Item(i["id"], i["kind"], i["created"], i["data"])
                    for i in self._db["items"].get(account_id, []) if kind in (None, i["kind"])]

    def delete(self, account_id: str, item_id: str) -> bool:
        with self._lock:
            items = self._db["items"].get(account_id, [])
            n = len(items)
            items[:] = [i for i in items if i["id"] != item_id]
            if len(items) != n:
                self._save()
            return len(items) != n

    def export(self, account_id: str) -> dict[str, Any]:
        with self._lock:
            a = self._db["accounts"].get(account_id)
            if not a:
                return {}
            return {"account": {"id": account_id, "email": a["email"], "created": a["created"],
                                "role": a.get("role", ""), "name": a.get("name", "")},
                    "profile": a.get("profile", {}), "prefs": a.get("prefs", {}),
                    "items": list(self._db["items"].get(account_id, []))}

    def erase(self, account_id: str) -> bool:
        with self._lock:
            gone = self._db["accounts"].pop(account_id, None) is not None
            self._db["items"].pop(account_id, None)
            if gone:
                self._save()
            return gone


def _clean(data: dict[str, Any]) -> dict[str, Any]:
    """Bound and JSON-normalise item data: no oversized or non-JSON values."""
    try:
        txt = json.dumps(data, ensure_ascii=False)
    except (TypeError, ValueError) as e:
        raise AccountError("Item data must be plain JSON.") from e
    if len(txt) > MAX_FIELD_CHARS * 4:
        raise AccountError("Item is too large to save.")
    return json.loads(txt)


def prune_unknown_ids(data: dict[str, Any], known: Iterable[int]) -> dict[str, Any]:
    """Drop saved listing ids that no longer exist (provider removed from the directory)."""
    k = set(known)
    out = dict(data)
    for key in ("listing_id", "listing_ids", "ids"):
        v = out.get(key)
        if isinstance(v, int):
            out[key] = v if v in k else None
        elif isinstance(v, list):
            out[key] = [i for i in v if i in k]
    return out
