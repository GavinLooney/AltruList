(function () {
  "use strict";
  var grid = document.getElementById("grid"), msg = document.getElementById("msg");
  function el(t, c, x) { var n = document.createElement(t); if (c) n.className = c; if (x != null) n.textContent = String(x); return n; }
  function kv(pairs) {
    var dl = el("dl", "kv");
    pairs.forEach(function (p) { dl.appendChild(el("dt", null, p[0])); var dd = el("dd", p[2] || null, p[1]); dl.appendChild(dd); });
    return dl;
  }
  function card(title, body) { var c = el("section", "card"); c.appendChild(el("h2", null, title)); c.appendChild(body); grid.appendChild(c); }
  function table(head, rows) {
    var t = el("table"), h = el("tr"); head.forEach(function (x) { h.appendChild(el("th", null, x)); }); t.appendChild(h);
    if (!rows.length) { var r = el("tr"); var td = el("td", null, "Nothing yet"); td.colSpan = head.length; r.appendChild(td); t.appendChild(r); }
    rows.forEach(function (row) { var r2 = el("tr"); row.forEach(function (x) { r2.appendChild(el("td", null, x)); }); t.appendChild(r2); });
    return t;
  }
  function call(path, payload) {
    return fetch(path, { method: payload === undefined ? "GET" : "POST", headers: { "Content-Type": "application/json" },
      body: payload === undefined ? undefined : JSON.stringify(payload), credentials: "same-origin" })
      .then(function (r) { return r.json().then(function (j) { return { status: r.status, body: j }; }); });
  }
  function render(d) {
    grid.textContent = "";
    var s = d.sync || {}, w = d.web || {}, dir = d.directory || {}, u = d.llm_usage_today || {};
    card("Directory sync", kv([["Status", s.status || "never run", s.healthy ? "ok" : "bad"], ["Healthy", s.healthy ? "yes" : "no", s.healthy ? "ok" : "bad"],
      ["Last run (hours ago)", s.age_hours != null ? s.age_hours : "-"], ["Listings", s.total_listings != null ? s.total_listings : (dir.providers || "-")],
      ["Added / updated / removed", [s.added, s.updated, s.removed_or_unpublished].map(function (x) { return x == null ? "-" : x; }).join(" / ")],
      ["Needs attention", s.needs_attention ? "YES" : "no", s.needs_attention ? "bad" : null], ["Error", s.error || "none"]]));
    card("Loaded directory", kv([["Providers", dir.providers], ["Categories", dir.categories], ["Data age (hours)", dir.data_age_hours], ["Source", dir.source]]));
    card("Chat service", kv([["AI backend", w.ai_backend], ["Active sessions", w.active_sessions], ["Conversations started", w.sessions], ["Messages handled", w.chat],
      ["Rate-limited", w.rate_limited], ["Blocked origins", w.bad_origin], ["Bad requests", w.bad_request], ["Server errors", w.errors],
      ["Paused", w.paused ? "yes" : "no", w.paused ? "bad" : "ok"]]));
    document.getElementById("pause").textContent = w.paused ? "Resume chat" : "Pause chat";
    card("AI usage today (mock = 0)", kv([["Paid calls enabled", u.paid_calls_enabled ? "yes" : "no", u.paid_calls_enabled ? "bad" : "ok"], ["Calls", u.calls], ["Input tokens", u.input_tokens],
      ["Output tokens", u.output_tokens], ["Est. cost (USD)", u.est_cost_usd], ["Token budget", u.token_budget], ["USD budget", u.usd_budget]]));
    var rec = d.recommendations || {}, fb = d.feedback || {};
    card("Recommendations", kv(Object.keys(rec).map(function (k) { return [k.replace(/_/g, " "), typeof rec[k] === "object" ? JSON.stringify(rec[k]) : rec[k]]; })));
    card("Feedback (anonymous)", kv(Object.keys(fb).map(function (k) { return [k.replace(/_/g, " "), typeof fb[k] === "object" ? JSON.stringify(fb[k]) : fb[k]]; })));
    card("Unmet demand (anonymous)", table(["Category", "Region", "Reason", "Count"], (d.unmet_demand || []).map(function (r) { return [r.category, r.region, r.reason, r.count]; })));
    card("Recruitment priorities for Letitia", table(["Category", "Demand", "Providers", "Priority"], (d.recruitment_priorities || []).map(function (r) { return [r.category, r.unmet_demand, r.current_providers, r.priority_score]; })));
    var sc = d.sync_schedule || {}, ce = d.change_events || {}, rv = d.reviews || {}, kn = d.knowledge || {}, dq = d.data_quality || {};
    card("Sync schedule", kv([["Last incremental (min ago)", sc.last_incremental_ok_age_min != null ? sc.last_incremental_ok_age_min : "never"],
      ["Last full (hours ago)", sc.last_full_ok_age_hours != null ? sc.last_full_ok_age_hours : "never"],
      ["Consecutive failures", sc.consecutive_failures, sc.consecutive_failures ? "bad" : "ok"], ["Next retry in (s)", sc.next_retry_in_s], ["Last error", sc.last_error || "none"]]));
    var note = el("p", "note", sc.scheduler_note || ""); grid.lastChild.appendChild(note);
    card("Change events", kv([["Audit chain intact", ce.audit_chain_intact ? "yes" : "NO", ce.audit_chain_intact ? "ok" : "bad"], ["Total recorded", ce.total_recorded],
      ["Last 24h", JSON.stringify(ce.last_24h || {})]]));
    var rec_ = (ce.recent || []).map(function (r) { return [r.kind, r.entity_id == null ? "-" : r.entity_id, r.outcome, r.source, r.age_min + "m"]; });
    card("Recent change events", table(["Kind", "Id", "Outcome", "Source", "Age"], rec_));
    card("Reviews and ratings", kv([["Published reviews held", rv.published_in_snapshot], ["Processed (this run)", rv.processed_this_run], ["Rating changes (this run)", rv.rating_changes_this_run]]));
    card("Recent rating changes", table(["Listing", "Old", "New", "Reviews", "Day"], (rv.recent_rating_changes || []).map(function (r) { return [r.listing_id, r.old, r.new, r.count, r.day]; })));
    card("Knowledge processing", kv([["Runs", kn.runs], ["Listings processed", kn.processed], ["Skipped (unchanged)", kn.skipped_unchanged], ["Removed", kn.removed], ["Listings with facts", kn.listings_with_facts], ["Facts", kn.facts_total]]));
    var comp = (dq.completeness || {});
    card("Vendor data completeness", table(["Field", "Have", "Missing", "%"], Object.keys(comp).map(function (k) { return [k.replace(/_/g, " "), comp[k].have, comp[k].missing, comp[k].pct + "%"]; })));
    var od = dq.outdated_profiles || {};
    card("Outdated profiles (>= " + (od.threshold_months || "?") + " months)", table(["Vendor", "Months"], (od.oldest || []).map(function (r) { return [r.name, r.months]; })));
    card("Verification", kv([["Verified by AltruList", (dq.verification || {}).verified], ["Verification not available", (dq.verification || {}).not_available], ["Listings with reviews", dq.with_reviews]]));
    var si = d.shared_intelligence || {}, cr = si.common_requirements || {};
    card("Truly to Letitia: coverage gaps", table(["Category", "Requests", "Providers"], (si.underserved_categories || []).map(function (r) { return [r.category, r.requests, r.providers]; })));
    card("Geographic gaps (unmet requests)", table(["State", "Requests"], (si.geographic_gaps || []).map(function (r) { return [r.state, r.unmet_requests]; })));
    card("Common requirements (anonymous)", kv([["Requests analysed", cr.total], ["Org sizes", JSON.stringify(cr.org_size || [])], ["Budget bands", JSON.stringify(cr.budget_band || [])], ["Goal bands", JSON.stringify(cr.goal_band || [])]]));
    var rg = d.registrations_private || {};
    card("Registrations (private, management only)", rg.note ? el("p", "note", rg.note) : kv([["Today", JSON.stringify(rg.today)], ["Last 7 days", JSON.stringify(rg.last_7_days)]]));
    var pw = d.page_watch || {};
    card("Public page watch", pw.note ? el("p", "note", pw.note) : kv([["Changed pages", pw.changed], ["Alerts", (pw.alerts || []).length, (pw.alerts || []).length ? "bad" : "ok"], ["Errors", pw.errors]]));
    var rs = (d.research || {});
    if (rs.configured === false) { card("Live research", el("p", "note", rs.note || "Not configured.")); }
    else if (rs.status) {
      var us = rs.usage || {}, lim = us.limits || {}, ca = rs.cache || {}, st = rs.status || {};
      card("Live research status", kv([["Official-site research", st.official_site_research, st.official_site_research === "on" ? "bad" : "ok"],
        ["Independent web search", st.independent_web_search, st.independent_web_search === "on" ? "bad" : "ok"],
        ["Dashboard switch", st.dashboard_switch ? "enabled" : "disabled"], ["Search blocked because", st.search_blocked_reason || "n/a"],
        ["Agent", (rs.agent_status || {}).research]]));
      var rb = el("div"); [["Enable research", "enable"], ["Disable research", "disable"]].forEach(function (b) {
        var bt = el("button", null, b[0]); bt.type = "button"; bt.addEventListener("click", function () { call("/api/admin/research", { op: b[1] }).then(load); }); rb.appendChild(bt); });
      grid.lastChild.appendChild(rb);
      card("Research usage and cost", kv([["Research requests", us.requests], ["Web searches (all time)", us.searches], ["Searches today", us.searches_today],
        ["Pages retrieved", us.pages], ["Failed requests", us.failed], ["Spend today (USD)", us.usd_today], ["Spend this month (USD)", us.usd_month],
        ["Spend total (USD)", us.usd_total], ["Denied by limits", JSON.stringify(us.denials || {})]]));
      card("Research limits (change at runtime)", kv(Object.keys(lim).map(function (k) { return [k.replace(/_/g, " "), lim[k]]; })));
      card("Research cache and freshness", kv([["Companies researched", ca.companies_researched], ["Facts stored", ca.facts], ["Topics tracked", ca.topics_tracked],
        ["Topics out of date", ca.topics_stale, ca.topics_stale ? "bad" : "ok"], ["Cache hit rate", ca.cache_hit_rate == null ? "no lookups yet" : ca.cache_hit_rate],
        ["Invalidations (source changed)", ca.invalidations], ["Simulated (test) evidence", ca.simulated_evidence]]));
      var vc = rs.vendor_intelligence_completeness || {};
      card("Vendor intelligence completeness", kv([["Listings", vc.listings], ["With researched facts", vc.with_researched_facts], ["Coverage %", vc.pct == null ? "n/a" : vc.pct],
        ["With a published contact", vc.with_published_contact], ["Unverified claims held", rs.unverified_claims]]));
      var cf = (rs.conflicting_information || {});
      card("Conflicting source information", table(["Company", "Topic", "Note"], (cf.items || []).map(function (r) { return [r.company_id, r.topic, r.note]; })));
      var qa = rs.customer_questions_answered || {};
      card("Customer questions answered", kv([["Total", qa.total], ["Needed clarification", qa.needed_clarification], ["Contact assistance requests", rs.contact_assistance_requests],
        ["By kind", JSON.stringify(qa.by_kind || {})], ["Research outcomes", JSON.stringify(rs.research_outcomes || {})], ["Research failures", JSON.stringify((rs.failures || {}).by_code || {})]]));
      var se = rs.security_events || {};
      card("Research security events", kv([["Safety events", JSON.stringify(se.safety_events || {})], ["Budget denials", JSON.stringify(se.budget_denials || {})], ["Blocked URLs / pages", JSON.stringify(se.blocked_urls_or_pages || {})]]));
      var lo = rs.letitia_opportunities || {}, pu = rs.proposed_vendor_updates || {};
      card("Letitia opportunities", table(["Category", "Region", "External providers found"], (lo.external_providers || []).map(function (r) { return [r.category, r.region, r.external_providers_found]; })));
      card("Proposed vendor updates (human approval required)", kv([["Pending", pu.pending], ["By status", JSON.stringify(pu.by_status || {})], ["Rule", "Nothing is written to WordPress; approved items become an owner change list."]]));
    }
    var ag = d.agents || {};
    card("Agents", kv([["Truly", (ag.truly || {}).status + " (" + (ag.truly || {}).backend + ")"], ["Letitia", (ag.letitia || {}).status], ["Letitia outbound", (ag.letitia || {}).outbound_messaging], ["Sync scheduler", (ag.sync_scheduler || {}).status]]));
    card("Safety", kv([["Safety events", d.safety_events], ["Emergency shutdown (config)", d.emergency_shutdown ? "ON" : "off", d.emergency_shutdown ? "bad" : "ok"], ["Environment", d.environment]]));
  }
  function load() { call("/api/admin/summary").then(function (r) { if (r.status !== 200) { msg.textContent = (r.body && r.body.message) || "Not authorized."; return; } msg.textContent = ""; render(r.body); }); }
  document.getElementById("reload").addEventListener("click", load);
  document.getElementById("pause").addEventListener("click", function () {
    var paused = this.textContent.indexOf("Resume") === 0;
    call("/api/admin/pause", { paused: !paused }).then(load);
  });
  document.getElementById("refresh").addEventListener("click", function () {
    msg.textContent = "Refreshing from the public directory (read-only; takes ~30s)...";
    call("/api/admin/refresh", {}).then(function (r) { msg.textContent = r.status === 200 ? "Directory refreshed." : ((r.body && r.body.message) || "Refresh failed."); load(); });
  });
  function act(name, label) {
    msg.textContent = label + "...";
    call("/api/admin/action", { name: name }).then(function (r) {
      msg.textContent = r.status === 200 ? label + " finished: " + JSON.stringify(r.body.result) : ((r.body && r.body.message) || label + " failed.");
      load();
    });
  }
  document.getElementById("sync-inc").addEventListener("click", function () { act("sync_incremental", "Incremental sync"); });
  document.getElementById("sync-full").addEventListener("click", function () { act("sync_full", "Full reconcile"); });
  document.getElementById("pages").addEventListener("click", function () { act("check_pages", "Page check"); });
  document.getElementById("emergency").addEventListener("click", function () {
    if (!window.confirm("Stop Truly answering and disable any paid AI backend?")) return;
    call("/api/admin/emergency", {}).then(function () { msg.textContent = "Emergency shutdown applied: chat paused, paid backend disabled."; load(); });
  });
  load();
})();
