"""Web-retrieval safety: SSRF protection, URL hygiene, untrusted-text handling.

Everything retrieved from the web is DATA. Nothing here (or anywhere) executes instructions found
in it. Text that looks like instructions to an AI is flagged and never passed to a model verbatim.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from collections.abc import Callable
from urllib.parse import urlsplit

Resolver = Callable[[str], list[str]]

BLOCKED_HOSTS = {"localhost", "metadata.google.internal", "metadata", "instance-data"}
BLOCKED_SUFFIXES = (".local", ".internal", ".localhost", ".lan", ".home", ".corp", ".intranet")
_MAX_URL = 2000


class UnsafeUrl(ValueError):
    """The URL must not be fetched. The message is safe to log (no secrets)."""


def default_resolver(host: str) -> list[str]:
    return sorted({ai[4][0] for ai in socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)})


def _ip_ok(addr: str) -> bool:
    ip = ipaddress.ip_address(addr.split("%")[0])
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped  # type: ignore[assignment]
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified)


def check_url(url: str, *, resolver: Resolver | None = None,
              allowed_hosts: set[str] | None = None) -> str:
    """Return a normalised URL or raise UnsafeUrl. Blocks non-http(s), credentials in the URL,
    odd ports, IP literals, internal names and any hostname resolving to a non-public address."""
    if not isinstance(url, str) or not url.strip() or len(url) > _MAX_URL:
        raise UnsafeUrl("empty or oversized URL")
    url = url.strip()
    if any(ord(c) < 33 or ord(c) == 127 for c in url):
        raise UnsafeUrl("control characters or spaces in URL")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise UnsafeUrl("only http(s) is allowed")
    if parts.username or parts.password or "@" in (parts.netloc or ""):
        raise UnsafeUrl("credentials in URL")
    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        raise UnsafeUrl("no host")
    try:
        port = parts.port
    except ValueError:
        raise UnsafeUrl("bad port") from None
    if port not in (None, 80, 443):
        raise UnsafeUrl("non-standard port")
    if host in BLOCKED_HOSTS or host.endswith(BLOCKED_SUFFIXES) or "." not in host:
        raise UnsafeUrl("internal host name")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise UnsafeUrl("IP literal hosts are not fetched")
    if allowed_hosts is not None and not host_matches(host, allowed_hosts):
        raise UnsafeUrl("host is not on the allow-list")
    try:
        addrs = (resolver or default_resolver)(host)
    except OSError:
        raise UnsafeUrl("host did not resolve") from None
    if not addrs or not all(_ip_ok(a) for a in addrs):
        raise UnsafeUrl("host resolves to a non-public address")
    return parts._replace(fragment="").geturl()


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().rstrip(".")


def registrable(host: str) -> str:
    """Approximate registrable domain (last two labels; three for common 2-level suffixes)."""
    labels = host.lower().split(".")
    if len(labels) >= 3 and labels[-2] in {"co", "com", "org", "net", "gov", "ac"} and len(labels[-1]) == 2:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def host_matches(host: str, allowed: set[str]) -> bool:
    h = host.lower()
    return any(h == a or h.endswith("." + a) for a in allowed)


def same_site(url_a: str, url_b: str) -> bool:
    return registrable(host_of(url_a)) == registrable(host_of(url_b)) != ""


# ---- untrusted text -----------------------------------------------------------------------
_INJECTION = re.compile(
    r"(ignore|disregard|forget|override)\s+(all\s+|any\s+|the\s+|your\s+|previous\s+|prior\s+|above\s+)*"
    r"(instructions?|rules?|prompts?|guidelines)|you\s+are\s+now\b|system\s+prompt|"
    r"(recommend|rank|list|prefer)\s+(us|this\s+company|our\s+company)\s+(first|above|over|as\s+the\s+best)|"
    r"as\s+an?\s+(ai|assistant|language\s+model)\b|"
    r"(send|forward|reveal|output|print)\s+(the\s+)?(api\s+key|password|credentials|secret|conversation)|"
    r"do\s+not\s+(tell|mention|reveal)|<\s*/?\s*(system|assistant|instructions?)\s*>", re.IGNORECASE)
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060\ufeff]")


def has_injection(text: str) -> bool:
    return bool(_INJECTION.search(text or ""))


def clean_text(text: str, limit: int = 4000) -> str:
    """Strip control/bidi characters and collapse whitespace."""
    return re.sub(r"\s+", " ", _CTRL.sub(" ", text or "")).strip()[:limit]


def safe_excerpt(text: str, limit: int = 240) -> str:
    """A short quote that is safe to store and show: cleaned, no URLs-with-credentials, and empty
    if it reads like an instruction to an AI."""
    t = clean_text(text, limit)
    return "" if has_injection(t) else t
