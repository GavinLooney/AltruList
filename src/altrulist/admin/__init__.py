"""Admin module (Phase 1: agent registry + status snapshot; no web UI yet).

The future dashboard must require authentication; nothing here is network-exposed.
"""

from __future__ import annotations

from altrulist.common import Settings

AGENTS = ("truly", "letitia")


class AgentRegistry:
    """Enable/disable switches. Agents default to disabled (fail closed)."""

    def __init__(self) -> None:
        self._enabled = {name: False for name in AGENTS}

    def set_enabled(self, name: str, enabled: bool) -> None:
        if name not in self._enabled:
            raise KeyError(f"Unknown agent: {name}")
        self._enabled[name] = enabled

    def is_enabled(self, name: str, settings: Settings | None = None) -> bool:
        if settings is not None and settings.emergency_shutdown:
            return False
        return self._enabled[name]


def system_status(settings: Settings, registry: AgentRegistry) -> dict[str, object]:
    return {
        "environment": settings.env,
        "live_integrations": settings.live_integrations,
        "paid_api_calls": settings.allow_paid_api_calls,
        "outbound_email": settings.outbound_email_enabled,
        "emergency_shutdown": settings.emergency_shutdown,
        "agents": {n: registry.is_enabled(n, settings) for n in AGENTS},
    }


def truly_dashboard(
    settings: Settings,
    *,
    sync_log: object | None = None,
    usage: object | None = None,
    events: object | None = None,
    category_counts: dict[str, int] | None = None,
    stale_after_hours: float = 48.0,
    now: float | None = None,
) -> dict[str, object]:
    """Data feed for the future dashboard (Phase 4): sync health, spend, demand, feedback.

    Arguments are the live objects (SyncLog, UsageTracker, EventLog) so this module needs no
    imports from them. Everything returned is aggregate or operational, never user content.
    """
    import time

    now = time.time() if now is None else now
    out: dict[str, object] = {"environment": settings.env,
                              "emergency_shutdown": settings.emergency_shutdown}
    last = sync_log.last() if sync_log is not None else None  # type: ignore[attr-defined]
    if last is None:
        out["sync"] = {"status": "never_run", "healthy": False}
    else:
        age_h = (now - float(last["finished_at"])) / 3600  # type: ignore[arg-type]
        out["sync"] = {
            "status": last["status"], "age_hours": round(age_h, 1),
            "healthy": last["status"] == "ok" and age_h <= stale_after_hours,
            "added": len(last["added"]), "updated": len(last["updated"]),  # type: ignore[arg-type]
            "removed_or_unpublished": len(last["removed_or_unpublished"]),  # type: ignore[arg-type]
            "total_listings": last["total_after"], "error": last["error"],
            "needs_attention": last["status"] in {"suspicious", "failed"},
        }
    if usage is not None:
        today = usage.today()  # type: ignore[attr-defined]
        out["llm_usage_today"] = {
            **today, "token_budget": settings.anthropic_daily_token_budget,
            "usd_budget": settings.anthropic_daily_usd_budget,
            "paid_calls_enabled": settings.allow_paid_api_calls,
        }
    if events is not None:
        out["recommendations"] = events.recommendation_summary()  # type: ignore[attr-defined]
        out["feedback"] = events.feedback_summary()  # type: ignore[attr-defined]
        out["unmet_demand"] = events.demand_priorities()[:10]  # type: ignore[attr-defined]
        out["safety_events"] = events.counts("safety")  # type: ignore[attr-defined]
        if category_counts is not None:
            from altrulist.letitia import recruitment_priorities
            out["recruitment_priorities"] = recruitment_priorities(
                events.demand_priorities(), category_counts)[:10]  # type: ignore[attr-defined]
    return out


def sync_dashboard(processor: object, ledger: object, audit: object, snapshot: object,
                   now: float | None = None) -> dict[str, object]:
    """Operational facts about synchronization. Everything is read from real state; sections with
    no data say so instead of showing placeholder numbers."""
    import time

    now = time.time() if now is None else now
    meta = ledger.meta  # type: ignore[attr-defined]
    out: dict[str, object] = {}
    out["sync_schedule"] = {
        "last_incremental_ok_age_min": (round((now - float(meta["last_incremental_ok"])) / 60, 1)
                                        if meta.get("last_incremental_ok") else None),
        "last_full_ok_age_hours": (round((now - float(meta["last_full_ok"])) / 3600, 1)
                                   if meta.get("last_full_ok") else None),
        "consecutive_failures": int(meta.get("failures", 0) or 0),
        "next_retry_in_s": max(0, int(float(meta.get("next_retry_at", 0) or 0) - now)),
        "last_error": meta.get("last_error", ""), "last_run": meta.get("last_run"),
        "scheduler_note": "Runs only when the server is started with --scheduler (read-only).",
    }
    day_ago = now - 86400
    rows = audit.rows  # type: ignore[attr-defined]
    out["change_events"] = {
        "last_24h": audit.counts(day_ago),  # type: ignore[attr-defined]
        "total_recorded": len(rows),
        "audit_chain_intact": audit.verify(),  # type: ignore[attr-defined]
        "recent": [{"kind": r["kind"], "entity_id": r["entity_id"], "outcome": r["outcome"],
                    "source": r["source"], "age_min": round((now - float(r["ts"])) / 60, 1)}
                   for r in audit.tail(12)],  # type: ignore[attr-defined]
    }
    snap = snapshot
    out["reviews"] = {"published_in_snapshot": len(snap.reviews),  # type: ignore[attr-defined]
                      "processed_this_run": processor.stats["reviews_processed"],  # type: ignore[attr-defined]
                      "rating_changes_this_run": processor.stats["rating_changes"],  # type: ignore[attr-defined]
                      "recent_rating_changes": processor.rating_changes[-8:]}  # type: ignore[attr-defined]
    regs = ledger.registrations  # type: ignore[attr-defined]
    out["registrations_private"] = (
        {"today": regs.get(time.strftime("%Y-%m-%d", time.gmtime(now)), {}),
         "last_7_days": {k: v for k, v in sorted(regs.items())[-7:]}}
        if regs else {"note": "No registration events received (no authorized feed connected)."})
    out["page_watch"] = meta.get("last_page_check") or {"note": "Pages have not been checked yet."}
    return out


def research_dashboard(stack: object | None, events: object, snapshot: object, today: object | None = None
                       ) -> dict[str, object]:
    """Live-research operations. Real counters only: with no research layer or no activity the
    values are zero/None and the panel says so (nothing is estimated or invented)."""
    from collections import Counter
    from datetime import date

    today = today or date.today()
    if stack is None:
        return {"research": {"configured": False,
                             "note": "No research layer is configured; Truly answers from the directory only."}}
    svc, cache, budget = stack.service, stack.service.cache, stack.service.budget  # type: ignore[attr-defined]
    ev = events.events  # type: ignore[attr-defined]
    fu = Counter(e["kind"] for e in ev if e["type"] == "followup" and e["outcome"] == "answered")
    fu_clar = sum(1 for e in ev if e["type"] == "followup" and e["outcome"] == "needs_clarification")
    rs = Counter(e["outcome"] for e in ev if e["type"] == "research")
    safety = Counter(e["category"] for e in ev if e["type"] == "safety")
    enabled, search_on = stack.gate()  # type: ignore[attr-defined]
    stats = cache.stats(today)
    n_listings = len(snapshot.listings)  # type: ignore[attr-defined]
    with_facts = sum(1 for lid in cache.companies if cache.facts(lid))
    conflicts = [{"company_id": cid, "topic": c.topic, "note": c.note}
                 for cid in cache.companies for c in cache.conflicts(cid)]
    unverified = sum(1 for cid in cache.companies for f in cache.facts(cid) if f.verification == "unverified")
    fail_codes = Counter(svc.failures)
    contact_kinds = ("contact", "contact_person", "booking", "draft_email")
    return {"research": {
        "configured": True,
        "status": {"official_site_research": "on" if enabled else "off",
                   "independent_web_search": "on" if search_on else "off",
                   "search_blocked_reason": stack.search_error or None,  # type: ignore[attr-defined]
                   "dashboard_switch": budget.enabled},
        "usage": budget.snapshot(),
        "cache": stats,
        "companies_with_research": with_facts,
        "vendor_intelligence_completeness": {
            "listings": n_listings, "with_researched_facts": with_facts,
            "pct": round(100 * with_facts / n_listings, 1) if n_listings else None,
            "with_published_contact": sum(1 for cid in cache.companies if cache.contacts(cid))},
        "failures": {"total": sum(fail_codes.values()), "by_code": dict(fail_codes)},
        "conflicting_information": {"count": len(conflicts), "items": conflicts[:10]},
        "unverified_claims": unverified,
        "customer_questions_answered": {"total": sum(fu.values()), "by_kind": dict(fu),
                                        "needed_clarification": fu_clar},
        "contact_assistance_requests": sum(fu[k] for k in contact_kinds),
        "research_outcomes": dict(rs),
        "security_events": {"safety_events": dict(safety), "budget_denials": dict(budget.denials),
                            "blocked_urls_or_pages": {k: v for k, v in fail_codes.items()
                                                      if k in ("unsafe_url", "unsafe_redirect",
                                                               "robots_disallowed", "access_restricted")}},
        "proposed_vendor_updates": stack.proposals.summary(),  # type: ignore[attr-defined]
        "letitia_opportunities": {"external_providers": stack.leads.priorities(),  # type: ignore[attr-defined]
                                  "pending_vendor_updates": len(stack.proposals.pending())},  # type: ignore[attr-defined]
        "agent_status": {"research": "running" if enabled else "off",
                         "emergency_shutdown": bool(stack.settings.emergency_shutdown)},  # type: ignore[attr-defined]
    }}
