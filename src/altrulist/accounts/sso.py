"""Sign-in via the existing WordPress login (no separate Truly credentials).

A small AltruList WordPress plugin (wordpress-plugin/truly-sso/) mints a short-lived HS256 token for
the logged-in WordPress user and puts it on the page that loads the Truly widget. Truly only verifies
the signature; passwords and WordPress cookies never reach Truly. Token claims are limited to an
opaque user id (`sub`), a role, and a display name. No email or phone.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from collections.abc import Callable
from dataclasses import dataclass

AUDIENCE = "truly"
MAX_TOKEN_AGE_S = 600  # tokens older than this are refused even if `exp` is later
LEEWAY_S = 30
ROLES = {"nonprofit", "vendor", "administrator", "subscriber", "customer", "other"}


class SSOError(ValueError):
    pass


@dataclass(frozen=True)
class WPIdentity:
    sub: str
    role: str
    name: str


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def mint(secret: str, sub: str, role: str = "nonprofit", name: str = "", *, now: float | None = None,
         ttl: int = 300, jti: str = "") -> str:
    """Mirror of the PHP plugin (used by tests and the local demo)."""
    n = int(now if now is not None else time.time())
    head = _b64e(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    body = _b64e(json.dumps({"sub": sub, "role": role, "name": name, "aud": AUDIENCE, "iat": n,
                             "exp": n + ttl, "jti": jti}, separators=(",", ":")).encode())
    sig = _b64e(hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
    return f"{head}.{body}.{sig}"


class ReplayGuard:
    """Remembers recent token ids so one token can be exchanged only once."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock, self.seen = clock, {}

    def check(self, jti: str, exp: float) -> bool:
        now = self.clock()
        self.seen = {k: v for k, v in self.seen.items() if v > now}
        if not jti or jti in self.seen:
            return False
        self.seen[jti] = exp + LEEWAY_S
        return True


def verify(token: str, secret: str, *, now: float | None = None, guard: ReplayGuard | None = None) -> WPIdentity:
    if not secret or len(secret) < 32:
        raise SSOError("Sign-in with WordPress isn't configured.")
    try:
        h, b, s = token.split(".")
        head = json.loads(_b64d(h))
        claims = json.loads(_b64d(b))
        sig = _b64d(s)
    except (ValueError, AttributeError, TypeError) as e:
        raise SSOError("Invalid sign-in token.") from e
    if head.get("alg") != "HS256":  # pinned: never trust the token to pick its algorithm ("none" etc.)
        raise SSOError("Invalid sign-in token.")
    good = hmac.new(secret.encode(), f"{h}.{b}".encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(sig, good):
        raise SSOError("Invalid sign-in token.")
    t = now if now is not None else time.time()
    try:
        exp, iat = float(claims["exp"]), float(claims["iat"])
    except (KeyError, TypeError, ValueError) as e:
        raise SSOError("Invalid sign-in token.") from e
    if claims.get("aud") != AUDIENCE or exp + LEEWAY_S < t or iat - LEEWAY_S > t or t - iat > MAX_TOKEN_AGE_S:
        raise SSOError("This sign-in has expired. Please reload the page.")
    sub = str(claims.get("sub", ""))
    if not 8 <= len(sub) <= 128:
        raise SSOError("Invalid sign-in token.")
    if guard is not None and not guard.check(str(claims.get("jti", "")), exp):
        raise SSOError("This sign-in was already used. Please reload the page.")
    role = str(claims.get("role", "other"))
    return WPIdentity(sub, role if role in ROLES else "other", str(claims.get("name", ""))[:60])
