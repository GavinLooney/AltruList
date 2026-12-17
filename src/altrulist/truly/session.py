"""Conversation sessions: isolated, expiring, structured memory only.

Isolation design:
- Session ids are 256-bit random tokens; unknown, malformed and expired ids are
  indistinguishable to callers (``get`` returns None), so ids cannot be probed.
- All per-user state lives on the Session object. The engine and directory index hold no
  per-user mutable state.
- Raw message text is NOT retained. Only structured needs (service, place, budget class,
  preferences) and the ids of vendors last shown are kept, in memory only, never on disk.
"""

from __future__ import annotations

import re
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from .needs import Needs

SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")


@dataclass(frozen=True)
class SessionConfig:
    idle_ttl_s: float = 30 * 60
    max_lifetime_s: float = 4 * 3600
    max_sessions: int = 1000
    max_turns: int = 60
    max_messages_per_minute: int = 20


class RateLimited(RuntimeError):
    pass


class SessionLimit(RuntimeError):
    pass


@dataclass
class Session:
    id: str
    created: float
    last_active: float
    needs: Needs = field(default_factory=Needs)
    last_results: list[int] = field(default_factory=list)  # listing ids shown, in order
    pending_options: list[str] = field(default_factory=list)  # categories offered to clarify
    clarifications_asked: int = 0
    turns: int = 0
    llm_calls: int = 0
    disclaimer_shown: bool = False
    followup_asked: bool = False
    demand_logged: set[tuple[str, str]] = field(default_factory=set)
    # ---- decision-process memory (structured; never raw text) ----
    rec_order: list[int] = field(default_factory=list)  # ids in the ORIGINAL recommendation order
    focus_id: int | None = None  # company currently being discussed ("this company")
    discussed: list[int] = field(default_factory=list)  # every company shown or discussed, in order
    rejected: set[int] = field(default_factory=set)
    comparisons: list[tuple[int, ...]] = field(default_factory=list)
    rfp: object | None = None  # truly.rfp.RFP while drafting a request for proposals
    stage: str = "exploring"  # exploring|shortlisted|evaluating|comparing|preparing_contact|deciding
    timeline: str = ""
    contacts_revealed: set[int] = field(default_factory=set)
    research_id: str = ""  # opaque key for per-conversation research budgets (not the session id)
    msg_times: deque[float] = field(default_factory=lambda: deque(maxlen=200))

    def forget(self) -> None:
        """Erase everything remembered about the user (privacy control)."""
        self.needs = Needs()
        self.last_results = []
        self.pending_options = []
        self.clarifications_asked = 0
        self.demand_logged = set()
        self.rec_order, self.discussed, self.comparisons = [], [], []
        self.focus_id, self.rejected, self.stage = None, set(), "exploring"
        self.timeline = ""
        self.contacts_revealed = set()
        self.rfp = None


class SessionStore:
    def __init__(self, config: SessionConfig | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.config = config or SessionConfig()
        self._clock = clock
        self._sessions: dict[str, Session] = {}
        self._lock = threading.RLock()

    def __len__(self) -> int:
        return len(self._sessions)

    def create(self) -> Session:
        with self._lock:
            self.purge_expired()
            if len(self._sessions) >= self.config.max_sessions:  # evict the most idle
                oldest = min(self._sessions.values(), key=lambda s: s.last_active)
                del self._sessions[oldest.id]
            now = self._clock()
            sid = secrets.token_urlsafe(32)
            s = Session(sid, now, now, research_id=secrets.token_hex(6))
            self._sessions[sid] = s
            return s

    def _expired(self, s: Session, now: float) -> bool:
        return (now - s.last_active > self.config.idle_ttl_s
                or now - s.created > self.config.max_lifetime_s)

    def get(self, session_id: object) -> Session | None:
        if not isinstance(session_id, str) or not SESSION_ID_RE.match(session_id):
            return None
        with self._lock:
            s = self._sessions.get(session_id)
            if s is None:
                return None
            now = self._clock()
            if self._expired(s, now):
                del self._sessions[session_id]
                return None
            s.last_active = now
            return s

    def delete(self, session_id: str) -> bool:
        with self._lock:
            return self._sessions.pop(session_id, None) is not None

    def purge_expired(self) -> int:
        with self._lock:
            now = self._clock()
            dead = [k for k, s in self._sessions.items() if self._expired(s, now)]
            for k in dead:
                del self._sessions[k]
            return len(dead)

    def check_and_count_turn(self, s: Session) -> None:
        """Enforce per-session turn cap and message rate; raises SessionLimit/RateLimited."""
        now = self._clock()
        if s.turns >= self.config.max_turns:
            raise SessionLimit("turn limit reached")
        recent = [t for t in s.msg_times if now - t < 60]
        if len(recent) >= self.config.max_messages_per_minute:
            raise RateLimited("too many messages")
        s.msg_times.append(now)
        s.turns += 1
