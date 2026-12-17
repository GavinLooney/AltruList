"""Founding-member acquisition funnel: a local SQLite prospect database (no network, no sends).

Primary metric: successful registrations and completed vendor listings -- not prospects collected
or drafts written. Letitia never contacts anyone; ``mark_contacted`` only *records* that the owner
sent an approved message himself. Contact emails (optional) must come from an official page.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from urllib.parse import urlparse

from altrulist.letitia import ProspectType

DEFAULT_DB = "data/local/letitia.db"


class Stage(str, Enum):
    DISCOVERED = "discovered"
    RESEARCHED = "researched"
    QUALIFIED = "qualified"
    DRAFTED = "drafted"
    APPROVED = "approved"
    CONTACTED = "contacted"
    RESPONDED = "responded"
    REGISTERED = "registered"
    LISTING_COMPLETED = "listing_completed"
    ACTIVE_FOUNDING_MEMBER = "active_founding_member"
    TRIAL_EXPIRING = "trial_expiring"
    CONVERTED = "converted"
    # terminal / exit states (reachable from anywhere)
    LAPSED = "lapsed"
    DECLINED = "declined"
    UNSUBSCRIBED = "unsubscribed"


FLOW = list(Stage)[:12]
EXITS = {Stage.LAPSED, Stage.DECLINED, Stage.UNSUBSCRIBED}
_RANK = {s: i for i, s in enumerate(FLOW)}
VENDOR_ONLY = {Stage.LISTING_COMPLETED, Stage.ACTIVE_FOUNDING_MEMBER, Stage.TRIAL_EXPIRING,
               Stage.CONVERTED}
TRIAL_MONTHS = 6  # six calendar months (approved for planning)
SCHEMA = """
CREATE TABLE IF NOT EXISTS prospects(
 id INTEGER PRIMARY KEY, ptype TEXT NOT NULL, organization TEXT NOT NULL, website TEXT DEFAULT '',
 domain TEXT DEFAULT '', dedupe_key TEXT UNIQUE NOT NULL, category TEXT DEFAULT '',
 state TEXT DEFAULT '', acquisition_source TEXT DEFAULT '', contact_email TEXT DEFAULT '',
 stage TEXT NOT NULL, sources TEXT DEFAULT '[]', facts TEXT DEFAULT '[]', approved_by TEXT DEFAULT '',
 trial_start TEXT DEFAULT '', trial_end TEXT DEFAULT '', plan TEXT DEFAULT '',
 existing_listing INTEGER DEFAULT 0, created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, prospect_id INTEGER, ts REAL,
 from_stage TEXT, to_stage TEXT, note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS suppression(key TEXT PRIMARY KEY, added REAL);
CREATE TABLE IF NOT EXISTS metrics(id INTEGER PRIMARY KEY, name TEXT, value REAL, day TEXT);
"""


class FunnelError(ValueError):
    pass


def norm_domain(url: str) -> str:
    u = url.strip().lower()
    if not u:
        return ""
    host = urlparse(u if "//" in u else "//" + u).netloc.split(":")[0]
    return host.removeprefix("www.")


def norm_name(name: str) -> str:
    n = re.sub(r"[^a-z0-9 ]", " ", name.lower())
    n = re.sub(r"\b(inc|llc|llp|ltd|co|corp|corporation|company|the)\b", " ", n)
    return " ".join(n.split())


def dedupe_key(ptype: str, organization: str, website: str = "", state: str = "") -> str:
    d = norm_domain(website)
    return f"{ptype}:d:{d}" if d else f"{ptype}:n:{norm_name(organization)}:{state.strip().lower()}"


def add_months(day: str, months: int) -> str:
    """Calendar-month arithmetic; clamps to month end (Aug 31 + 6 months = Feb 28/29)."""
    import calendar
    y, m, d = (int(x) for x in day.split("-"))
    m0 = m - 1 + months
    y, m = y + m0 // 12, m0 % 12 + 1
    return f"{y:04d}-{m:02d}-{min(d, calendar.monthrange(y, m)[1]):02d}"


def _day(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(ts))


@dataclass(frozen=True)
class P:
    id: int
    ptype: str
    organization: str
    website: str
    category: str
    state: str
    acquisition_source: str
    stage: Stage
    sources: tuple[str, ...]
    approved_by: str
    trial_start: str
    trial_end: str
    plan: str
    existing_listing: bool


class ProspectDB:
    def __init__(self, path: str | Path = DEFAULT_DB, directory_snapshot=None):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.snapshot = directory_snapshot
        self._dir_domains: set[str] = set()
        self._dir_names: set[str] = set()
        if directory_snapshot is not None:
            for li in directory_snapshot.listings:
                if li.website:
                    self._dir_domains.add(norm_domain(li.website))
                self._dir_names.add(norm_name(li.name))

    def close(self) -> None:
        self.db.close()

    # -- helpers
    def _row(self, r: sqlite3.Row) -> P:
        return P(r["id"], r["ptype"], r["organization"], r["website"], r["category"], r["state"],
                 r["acquisition_source"], Stage(r["stage"]), tuple(json.loads(r["sources"])),
                 r["approved_by"], r["trial_start"], r["trial_end"], r["plan"],
                 bool(r["existing_listing"]))

    def get(self, pid: int) -> P:
        r = self.db.execute("SELECT * FROM prospects WHERE id=?", (pid,)).fetchone()
        if r is None:
            raise FunnelError(f"No prospect {pid}.")
        return self._row(r)

    def all(self, ptype: str | None = None) -> list[P]:
        if ptype:
            rows = self.db.execute("SELECT * FROM prospects WHERE ptype=? ORDER BY id", (ptype,))
        else:
            rows = self.db.execute("SELECT * FROM prospects ORDER BY id")
        return [self._row(r) for r in rows]

    def _log(self, pid: int, a: str, b: str, note: str = "") -> None:
        self.db.execute("INSERT INTO events(prospect_id,ts,from_stage,to_stage,note) VALUES(?,?,?,?,?)",
                        (pid, time.time(), a, b, note))

    def is_suppressed(self, *keys: str) -> bool:
        return any(k and self.db.execute("SELECT 1 FROM suppression WHERE key=?", (k.strip().lower(),))
                   .fetchone() for k in keys)

    # -- intake
    def add(self, organization: str, ptype: ProspectType | str = ProspectType.VENDOR, *,
            website: str = "", category: str = "", state: str = "", source: str = "",
            source_url: str = "", contact_email: str = "") -> tuple[P, bool]:
        """Add a prospect. Returns (prospect, created). Duplicates return the existing record."""
        pt = ProspectType(ptype).value
        if not organization.strip():
            raise FunnelError("Organization name required.")
        if source_url and not source_url.startswith(("http://", "https://")):
            raise FunnelError("source_url must be an http(s) URL.")
        key = dedupe_key(pt, organization, website, state)
        r = self.db.execute("SELECT * FROM prospects WHERE dedupe_key=?", (key,)).fetchone()
        if r is None and website:  # same org with / without website recorded
            r = self.db.execute("SELECT * FROM prospects WHERE ptype=? AND dedupe_key=?",
                                (pt, dedupe_key(pt, organization, "", state))).fetchone()
        if r is not None:
            return self._row(r), False
        if self.is_suppressed(contact_email, norm_domain(website)):
            raise FunnelError("Prospect is on the suppression list.")
        existing = pt == "vendor" and (norm_domain(website) in self._dir_domains
                                       or norm_name(organization) in self._dir_names)
        now = time.time()
        cur = self.db.execute(
            "INSERT INTO prospects(ptype,organization,website,domain,dedupe_key,category,state,"
            "acquisition_source,contact_email,stage,sources,existing_listing,created,updated) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (pt, organization.strip(), website.strip(), norm_domain(website), key, category.strip(),
             state.strip(), source.strip(), contact_email.strip().lower(), Stage.DISCOVERED.value,
             json.dumps([source_url] if source_url else []), int(existing), now, now))
        self._log(cur.lastrowid, "", Stage.DISCOVERED.value, "added")
        self.db.commit()
        return self.get(cur.lastrowid), True

    def add_source(self, pid: int, url: str, fact: str = "") -> None:
        if not url.startswith(("http://", "https://")):
            raise FunnelError("Sources must be public http(s) URLs.")
        p = self.get(pid)
        srcs = list(p.sources)
        if url not in srcs:
            srcs.append(url)
        facts = json.loads(self.db.execute("SELECT facts FROM prospects WHERE id=?", (pid,))
                           .fetchone()[0])
        if fact.strip():
            facts.append({"fact": fact.strip(), "source": url})
        self.db.execute("UPDATE prospects SET sources=?,facts=?,updated=? WHERE id=?",
                        (json.dumps(srcs), json.dumps(facts), time.time(), pid))
        self.db.commit()

    def facts(self, pid: int) -> list[dict[str, str]]:
        return json.loads(self.db.execute("SELECT facts FROM prospects WHERE id=?", (pid,))
                          .fetchone()[0])

    # -- transitions
    def advance(self, pid: int, to: Stage | str, *, by: str = "", note: str = "",
                trial_start: str = "", plan: str = "") -> P:
        p = self.get(pid)
        to = Stage(to)
        if p.stage in EXITS:
            raise FunnelError(f"Prospect is {p.stage.value}; no further transitions.")
        if to is Stage.UNSUBSCRIBED:
            return self.unsubscribe(pid, note)
        if to in EXITS:
            self.db.execute("UPDATE prospects SET stage=?,updated=? WHERE id=?",
                            (to.value, time.time(), pid))
            self._log(pid, p.stage.value, to.value, note)
            self.db.commit()
            return self.get(pid)
        if p.ptype == "nonprofit" and to in VENDOR_ONLY:
            raise FunnelError(f"{to.value} applies to vendors only.")
        if _RANK[to] <= _RANK[p.stage]:
            raise FunnelError(f"Cannot move backwards from {p.stage.value} to {to.value}.")
        if to is Stage.QUALIFIED and not (p.sources and p.category):
            raise FunnelError("Qualification needs a category and at least one public source.")
        if to is Stage.APPROVED:
            if not by.strip():
                raise FunnelError("Approval needs the approver's name.")
            if not p.sources:
                raise FunnelError("Approval needs a recorded public source.")
            if _RANK[p.stage] < _RANK[Stage.DRAFTED]:
                raise FunnelError("Only a drafted prospect can be approved.")
            self.db.execute("UPDATE prospects SET approved_by=? WHERE id=?", (by.strip(), pid))
        if to is Stage.CONTACTED and not p.approved_by:
            raise FunnelError("Cannot record contact before human approval.")
        if to is Stage.ACTIVE_FOUNDING_MEMBER:
            if p.existing_listing and p.plan == "paid":
                raise FunnelError("Existing paying member: not eligible for the founding trial.")
            start = trial_start or _day(time.time())
            end = add_months(start, TRIAL_MONTHS)
            self.db.execute("UPDATE prospects SET trial_start=?,trial_end=? WHERE id=?",
                            (start, end, pid))
        if to is Stage.CONVERTED and plan not in ("monthly", "annual"):
            raise FunnelError("Conversion needs plan='monthly' or 'annual'.")
        if plan:
            self.db.execute("UPDATE prospects SET plan=? WHERE id=?", (plan, pid))
        self.db.execute("UPDATE prospects SET stage=?,updated=? WHERE id=?",
                        (to.value, time.time(), pid))
        self._log(pid, p.stage.value, to.value, note)
        self.db.commit()
        return self.get(pid)

    def unsubscribe(self, pid: int, note: str = "") -> P:
        p = self.get(pid)
        row = self.db.execute("SELECT contact_email,domain FROM prospects WHERE id=?", (pid,)).fetchone()
        for k in (row["contact_email"], row["domain"]):
            if k:
                self.db.execute("INSERT OR IGNORE INTO suppression VALUES(?,?)", (k.lower(), time.time()))
        self.db.execute("UPDATE prospects SET stage=?,updated=? WHERE id=?",
                        (Stage.UNSUBSCRIBED.value, time.time(), pid))
        self._log(pid, p.stage.value, Stage.UNSUBSCRIBED.value, note or "unsubscribe")
        self.db.commit()
        return self.get(pid)

    def record_metric(self, name: str, value: float, day: str = "") -> None:
        self.db.execute("INSERT INTO metrics(name,value,day) VALUES(?,?,?)",
                        (name, float(value), day or _day(time.time())))
        self.db.commit()

    def latest_metric(self, name: str) -> float | None:
        r = self.db.execute("SELECT value FROM metrics WHERE name=? ORDER BY day DESC,id DESC",
                            (name,)).fetchone()
        return None if r is None else float(r[0])

    def stage_history(self, pid: int) -> list[tuple[str, str, str]]:
        return [(_day(r["ts"]), r["to_stage"], r["note"]) for r in
                self.db.execute("SELECT * FROM events WHERE prospect_id=? ORDER BY id", (pid,))]
