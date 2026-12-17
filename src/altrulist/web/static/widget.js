/* Truly chat widget: embeddable, dependency-free. All server data is inserted with textContent;
 * links are re-validated here (http/https only). Usage:
 *   <script src="https://HOST/widget.js" data-mode="launcher"></script>   (floating launcher)
 *   <script src="https://HOST/widget.js" data-mode="page"></script>       (full-page chat)
 * Optional: data-api="https://HOST" (defaults to the script's own origin), data-open="true",
 * data-first-message="text" (sent automatically when the chat first opens).
 */
(function () {
  "use strict";
  var script = document.currentScript;
  var base = (script && script.dataset.api) || (script ? new URL(script.src).origin : "");
  var mode = (script && script.dataset.mode) || "launcher";
  var cssUrl = new URL("widget.css", script ? script.src : location.href).href;
  var LEVELS = ["strong", "moderate", "limited", "unverified", "insufficient", "concerns"];
  var MAX_LEN = 1000;

  var state = { sid: null, busy: false, cfg: null, lastText: null, open: mode === "page" };

  // ---------- tiny DOM helpers ----------
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = String(text);
    return n;
  }
  function safeHref(u) {
    try {
      var x = new URL(u);
      return (x.protocol === "https:" || x.protocol === "http:") && !x.username && !x.password ? x.href : "";
    } catch (e) { return ""; }
  }
  function link(label, url, cls) {
    var h = safeHref(url);
    if (!h) return null;
    var a = el("a", cls || "link", label);
    a.href = h; a.target = "_blank"; a.rel = "noopener noreferrer nofollow ugc";
    return a;
  }
  // Text with line breaks; http(s) URLs become links (the server only lets audited source URLs through).
  function richText(parent, text) {
    var re = /(https?:\/\/[^\s)<>\]]+)/g;
    String(text).split(re).forEach(function (part, i) {
      if (i % 2 === 1) { var a = link(part, part); parent.appendChild(a || document.createTextNode(part)); }
      else if (part) parent.appendChild(document.createTextNode(part));
    });
  }

  // ---------- API ----------
  function api(path, payload, timeoutMs) {
    var ctl = new AbortController();
    var t = setTimeout(function () { ctl.abort(); }, timeoutMs || 20000);
    return fetch(base + path, {
      method: payload === undefined ? "GET" : "POST",
      headers: { "Content-Type": "application/json" },
      body: payload === undefined ? undefined : JSON.stringify(payload),
      signal: ctl.signal, credentials: "omit"
    }).then(function (r) {
      clearTimeout(t);
      return r.json().catch(function () { return {}; }).then(function (j) { return { status: r.status, body: j }; });
    }, function (e) { clearTimeout(t); throw e; });
  }

  // ---------- build UI ----------
  var host = el("div"); host.id = "truly-widget-host";
  var root = host.attachShadow({ mode: "open" });
  var link$ = el("link"); link$.rel = "stylesheet"; link$.href = cssUrl; root.appendChild(link$);
  var wrap = el("div", "wrap " + (mode === "page" ? "page" : "floating"));
  root.appendChild(wrap);

  var launcher = el("button", "launcher");
  launcher.type = "button";
  // Truly's own mark (static, trusted SVG constant; no server data is ever inserted as markup)
  var LOGO = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" aria-hidden="true" focusable="false"><defs><linearGradient id="tg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#2b78a3"/><stop offset="1" stop-color="#174e68"/></linearGradient></defs><circle cx="32" cy="32" r="32" fill="url(#tg)"/><rect x="16" y="19" width="32" height="8" rx="4" fill="#fff"/><rect x="28" y="19" width="8" height="29" rx="4" fill="#fff"/><path class="spark" d="M49 8 L51.2 14.2 L57.5 16.5 L51.2 18.8 L49 25 L46.8 18.8 L40.5 16.5 L46.8 14.2 Z" fill="#64c5b8"/><path class="spark2" d="M55 27 L56 29.7 L58.7 30.7 L56 31.7 L55 34.4 L54 31.7 L51.3 30.7 L54 29.7 Z" fill="#fff" opacity=".9"/></svg>';
  function logoNode(cls) {
    var s = el("span", cls);
    var doc = new DOMParser().parseFromString(LOGO, "image/svg+xml");  // parsed as XML: no script/HTML injection path
    s.appendChild(document.importNode(doc.documentElement, true));
    return s;
  }
  var launcherIcon = logoNode("launcher-icon");
  var launcherLabel = el("span", "launcher-label", "Ask Truly");
  launcher.append(launcherLabel, launcherIcon);
  launcher.setAttribute("aria-haspopup", "dialog");
  launcher.setAttribute("aria-label", "Ask Truly, your AI nonprofit concierge");
  setTimeout(function () { launcher.classList.add("compact"); }, 9000);  // label tucks away after a few seconds

  var panel = el("section", "panel");
  panel.setAttribute("role", "dialog"); panel.setAttribute("aria-label", "Truly chat");
  var header = el("header", "header");
  var logo = logoNode("logo");
  var titles = el("div", "titles");
  var title = el("div", "title", "Truly"); var tagline = el("div", "tagline", "");
  titles.append(title, tagline);
  var menuBtn = el("button", "icon-btn", "⋯"); menuBtn.type = "button"; menuBtn.setAttribute("aria-label", "Menu");
  var closeBtn = el("button", "icon-btn close", "×"); closeBtn.type = "button"; closeBtn.setAttribute("aria-label", "Close chat");
  header.append(logo, titles, menuBtn, closeBtn);
  var menu = el("div", "menu hidden");
  menu.setAttribute("role", "menu");
  var demo = el("div", "demo hidden");
  var remembered = el("div", "remembered hidden");
  var log = el("div", "log"); log.setAttribute("role", "log"); log.setAttribute("aria-live", "polite");
  var form = el("form", "composer");
  var input = el("textarea", "input"); input.rows = 1; input.maxLength = MAX_LEN;
  input.placeholder = "Describe what your nonprofit needs…"; input.setAttribute("aria-label", "Your message");
  var send = el("button", "send", "Send"); send.type = "submit";
  form.append(input, send);
  var footer = el("div", "footer", "Provider details are vendor-written unless marked. Truly can't vouch for any provider.");
  panel.append(header, menu, demo, remembered, log, form, footer);
  wrap.append(panel);
  if (mode !== "page") wrap.append(launcher);
  document.body.appendChild(host);

  // ---------- rendering ----------
  function scrollDown() { log.scrollTop = log.scrollHeight; }
  function addBubble(who, build) {
    var row = el("div", "msg " + who);
    var b = el("div", "bubble"); build(b); row.appendChild(b); log.appendChild(row); scrollDown(); return row;
  }
  function addUser(text) { addBubble("user", function (b) { b.textContent = text; }); }
  function addNote(text) { log.appendChild(el("div", "sys", text)); scrollDown(); }

  function typing() {
    var row = el("div", "msg bot typing");
    var b = el("div", "bubble"); b.setAttribute("aria-label", "Truly is typing");
    for (var i = 0; i < 3; i++) b.appendChild(el("span", "dot"));
    row.appendChild(b); log.appendChild(row); scrollDown(); return row;
  }
  function list(items, cls) {
    var ul = el("ul", cls || "list");
    items.forEach(function (t) { ul.appendChild(el("li", null, t)); });
    return ul;
  }

  function renderCard(c) {
    var card = el("article", "card");
    var head = el("div", "card-head");
    head.append(el("h3", "card-name", c.name), el("span", "fit fit-" + String(c.fit).split(" ")[0].toLowerCase(), c.fit));
    card.appendChild(head);
    if (c.services && c.services.length) {
      var chips = el("div", "chips");
      c.services.forEach(function (s) { chips.appendChild(el("span", "chip", s)); });
      if (c.services_more) chips.appendChild(el("span", "chip more", "+" + c.services_more + " more"));
      card.appendChild(chips);
    }
    var where = [c.location, c.serves ? "Serves: " + c.serves : ""].filter(Boolean).join(" · ");
    if (where) card.appendChild(el("div", "where", where));
    if (c.reasons && c.reasons.length) {
      card.appendChild(el("div", "sub", "Why it fits"));
      card.appendChild(list(c.reasons));
    }
    if (c.limitations && c.limitations.length) {
      card.appendChild(el("div", "sub", "Good to know"));
      card.appendChild(list(c.limitations, "list warn"));
    }
    var cr = c.credibility || {};
    var lvl = LEVELS.indexOf(cr.level) >= 0 ? cr.level : "insufficient";
    var box = el("details", "cred lvl-" + lvl);
    var sum = el("summary", null);
    sum.appendChild(el("span", "cred-badge", cr.label || "Credibility"));
    if (cr.summary && cr.summary.indexOf(cr.label) !== 0) sum.appendChild(document.createTextNode(" " + cr.summary));
    else sum.appendChild(document.createTextNode(" Details"));
    box.appendChild(sum);
    if (cr.evidence && cr.evidence.length) { box.appendChild(el("div", "sub", "Independent evidence")); box.appendChild(list(cr.evidence)); }
    if (cr.claims && cr.claims.length) { box.appendChild(el("div", "sub", "Vendor claims (not verified)")); box.appendChild(list(cr.claims)); }
    if (cr.gaps && cr.gaps.length) { box.appendChild(el("div", "sub", "Gaps")); box.appendChild(list(cr.gaps)); }
    if (cr.conflicts && cr.conflicts.length) { box.appendChild(el("div", "sub", "Conflicts")); box.appendChild(list(cr.conflicts, "list warn")); }
    card.appendChild(box);
    var actions = el("div", "actions");
    var a1 = link("View listing", c.listing_url, "btn primary"); if (a1) actions.appendChild(a1);
    var a2 = link("Website", c.website, "btn"); if (a2) actions.appendChild(a2);
    var more = el("button", "btn", "Tell me more"); more.type = "button";
    more.addEventListener("click", function () { ask("Tell me more about " + c.name); });
    actions.appendChild(more);
    var up = el("button", "btn thumb", "👍"), down = el("button", "btn thumb", "👎");
    up.type = down.type = "button"; up.setAttribute("aria-label", "Helpful"); down.setAttribute("aria-label", "Not helpful");
    function fb(helpful) {
      return function () {
        up.disabled = down.disabled = true;
        api("/api/feedback", { session_id: state.sid, listing_id: c.id, helpful: helpful }).then(function (r) {
          var ok = r.body && r.body.recorded;
          (helpful ? up : down).classList.add(ok ? "chosen" : "failed");
        }, function () { up.disabled = down.disabled = false; });
      };
    }
    up.addEventListener("click", fb(true)); down.addEventListener("click", fb(false));
    actions.append(up, down);
    card.appendChild(actions);
    return card;
  }

  function renderCompare(t) {
    var tbl = el("div", "compare-wrap"); var table = el("table", "compare");
    var thead = el("thead"), hr = el("tr"); hr.appendChild(el("th", null, ""));
    t.names.forEach(function (n, i) {
      var th = el("th", null); th.appendChild(el("div", "cmp-name", n));
      var a = link("View listing", (t.links || [])[i], "link"); if (a) th.appendChild(a);
      hr.appendChild(th);
    });
    thead.appendChild(hr); table.appendChild(thead);
    var tb = el("tbody");
    t.rows.forEach(function (r) {
      var tr = el("tr"); tr.appendChild(el("th", "rowhead", r.label));
      r.values.forEach(function (v) { tr.appendChild(el("td", null, v)); });
      tb.appendChild(tr);
    });
    table.appendChild(tb); tbl.appendChild(table);
    var out = el("div", "compare-block"); out.appendChild(tbl);
    if (t.differences && t.differences.length) { out.appendChild(el("div", "sub", "Key differences")); out.appendChild(list(t.differences)); }
    return out;
  }

  function renderNeeds(n) {
    remembered.textContent = "";
    var t = n && typeof n.text === "string" ? n.text : "";
    if (!t) { remembered.classList.add("hidden"); return; }
    remembered.classList.remove("hidden");
    remembered.appendChild(el("span", "rem-label", "What I understand: "));
    remembered.appendChild(el("span", null, t));
    var clear = el("button", "linkbtn", "Forget"); clear.type = "button";
    clear.addEventListener("click", function () { resetMemory(); });
    remembered.appendChild(clear);
  }

  function renderQuick(list_) {
    Array.prototype.forEach.call(log.querySelectorAll(".quick"), function (n) { n.remove(); });
    if (!list_ || !list_.length) return;
    var q = el("div", "quick");
    list_.forEach(function (t) {
      var b = el("button", "qr", t); b.type = "button";
      b.addEventListener("click", function () { ask(t); });
      q.appendChild(b);
    });
    log.appendChild(q); scrollDown();
  }

  function downloadRfp(fmt, btn) {
    btn.disabled = true;
    api("/api/rfp", { session_id: state.sid, format: fmt }).then(function (r) {
      btn.disabled = false;
      if (r.status !== 200) { addNote((r.body && r.body.message) || "No RFP draft yet."); return; }
      var types = { md: "text/markdown", html: "text/html", txt: "text/plain" };
      var blob = new Blob([r.body.content], { type: (types[fmt] || "text/plain") + ";charset=utf-8" });
      var a = document.createElement("a");
      a.href = URL.createObjectURL(blob); a.download = r.body.filename || "AltruList-RFP." + fmt;
      root.appendChild(a); a.click(); a.remove();
      setTimeout(function () { URL.revokeObjectURL(a.href); }, 2000);
    }, function () { btn.disabled = false; addNote("Couldn't download the draft. Try again."); });
  }

  function renderReply(r) {
    addBubble("bot", function (b) {
      if (r.text) { var p = el("div", "text"); richText(p, r.text); b.appendChild(p); }
      if (r.cards && r.cards.length) { var cs = el("div", "cards"); r.cards.forEach(function (c) { cs.appendChild(renderCard(c)); }); b.appendChild(cs); }
      if (r.compare) b.appendChild(renderCompare(r.compare));
      if (r.body) {
        var d = el("details", "body"); d.appendChild(el("summary", null, r.kind === "explain" ? "Ranking explanation" : "Full profile text"));
        var p2 = el("div", "text mono"); richText(p2, r.body); d.appendChild(p2);
        if (r.kind === "explain") d.open = true;
        b.appendChild(d);
      }
      (r.extras || []).forEach(function (t) { var n = el("div", "extra"); richText(n, t); b.appendChild(n); });
      if (r.rfp && r.rfp.formats) {
        var ra = el("div", "actions");
        r.rfp.formats.forEach(function (f) {
          var bt = el("button", "btn", "Download RFP (." + f + ")"); bt.type = "button";
          bt.addEventListener("click", function () { downloadRfp(f, bt); });
          ra.appendChild(bt);
        });
        b.appendChild(ra);
      }
      if (r.sources && r.sources.length) {
        var sd = el("details", "body"); sd.appendChild(el("summary", null, "Sources (" + r.sources.length + ")"));
        var ul = el("ul", "sources");
        r.sources.forEach(function (x) {
          var li = el("li"); var a = link(x.label, x.url); if (a) li.appendChild(a); else li.textContent = x.label;
          ul.appendChild(li);
        });
        sd.appendChild(ul); b.appendChild(sd);
      }
    });
    renderNeeds(r.needs);
    renderQuick(r.quick_replies);
  }

  function errorBubble(msg, retry) {
    addBubble("bot error", function (b) {
      b.appendChild(el("div", "text", msg));
      if (retry) {
        var btn = el("button", "btn", "Try again"); btn.type = "button";
        btn.addEventListener("click", function () { btn.closest(".msg").remove(); retry(); });
        b.appendChild(btn);
      }
    });
  }

  // ---------- behaviour ----------
  function setBusy(v) { state.busy = v; input.disabled = v; send.disabled = v; panel.classList.toggle("busy", v); if (!v && state.open) input.focus(); }

  var listingId = script && script.dataset.listingId ? parseInt(script.dataset.listingId, 10) : null;
  function startSession() {
    return api("/api/session", listingId ? { listing_id: listingId } : {}).then(function (r) {
      if (r.status !== 200) throw new Error(r.body && r.body.message || "Couldn't start a conversation.");
      state.sid = r.body.session_id; return r.body;
    });
  }

  function begin(first) {
    log.textContent = ""; renderNeeds({});
    var t = typing(); setBusy(true);
    startSession().then(function (s) {
      t.remove();
      addBubble("bot", function (b) { b.appendChild(el("div", "text", s.welcome)); });
      var sug = (s.suggestions && s.suggestions.length) ? s.suggestions : (state.cfg && state.cfg.branding.suggestions) || [];
      renderQuick(sug);
    }).catch(function (e) {
      t.remove(); errorBubble(friendly(e), begin);
    }).then(function () { setBusy(false); if (first) ask(first); });
  }

  function friendly(e) {
    if (e && e.name === "AbortError") return "That took too long. Please try again.";
    if (e && e.message && !/fetch|network|load/i.test(e.message)) return e.message;
    return "I can't reach Truly right now. Check your connection and try again.";
  }

  function ask(text, isRetry) {
    text = String(text || "").trim();
    if (!text || state.busy) return;
    if (!isRetry) addUser(text);
    Array.prototype.forEach.call(log.querySelectorAll(".quick"), function (n) { n.remove(); });
    var t = typing(); setBusy(true); state.lastText = text;
    var chained = false;
    var go = state.sid ? Promise.resolve() : startSession();
    go.then(function () { return api("/api/chat", { session_id: state.sid, message: text }); })
      .then(function (r) {
        if (r.status === 429) { var e = new Error("You're sending messages quickly. Please wait a few seconds."); e.soft = true; throw e; }
        if (r.status === 503) { var e2 = new Error((r.body && r.body.message) || "Truly is unavailable right now."); e2.soft = true; throw e2; }
        if (r.status !== 200) throw new Error((r.body && r.body.message) || "Something went wrong.");
        if (r.body.kind === "session_expired" && !isRetry) {      // recover: new session, resend once
          state.sid = null; t.remove();
          addNote("Your earlier conversation expired, so I'm starting fresh.");
          chained = true; state.busy = false; ask(text, true); return;
        }
        t.remove(); renderReply(r.body);
      })
      .catch(function (e) { t.remove(); errorBubble(friendly(e), function () { ask(text, true); }); })
      .then(function () { if (!chained) setBusy(false); });
  }

  function resetMemory() {
    if (!state.sid) return;
    api("/api/reset", { session_id: state.sid }).then(function () {
      renderNeeds({}); addNote("Done. I've forgotten what you told me; the conversation stays open.");
    }, function () { addNote("Couldn't reach Truly to reset. Try again."); });
  }
  function deleteConversation() {
    var sid = state.sid; state.sid = null;
    var done = sid ? api("/api/end", { session_id: sid }).catch(function () {}) : Promise.resolve();
    done.then(function () { begin(); addNote("Your conversation was deleted from Truly's memory."); });
  }

  // ---------- menu / open-close ----------
  function menuItem(label, fn) {
    var b = el("button", "menu-item", label); b.type = "button"; b.setAttribute("role", "menuitem");
    b.addEventListener("click", function () { menu.classList.add("hidden"); fn(); });
    menu.appendChild(b);
  }
  menuItem("New conversation", deleteConversation);
  menuItem("Forget what I've told Truly", resetMemory);
  menuItem("Delete this conversation", deleteConversation);
  menuItem("Privacy information", function () {
    var txt = (state.cfg && state.cfg.privacy) || "";
    addBubble("bot", function (b) { b.appendChild(el("div", "text", txt)); });
  });
  menuBtn.addEventListener("click", function () { menu.classList.toggle("hidden"); });

  function setOpen(v) {
    state.open = v;
    wrap.classList.toggle("open", v);
    launcher.setAttribute("aria-expanded", String(v));
    if (v) { if (!state.sid && !state.busy && !log.firstChild) begin(script && script.dataset.firstMessage); setTimeout(function () { input.focus(); }, 50); }
  }
  launcher.addEventListener("click", function () { setOpen(!state.open); });
  closeBtn.addEventListener("click", function () { if (mode === "page") deleteConversation(); else setOpen(false); });
  if (mode === "page") closeBtn.classList.add("hidden");
  document.addEventListener("keydown", function (e) { if (e.key === "Escape" && state.open && mode !== "page") { setOpen(false); launcher.focus(); } });
  form.addEventListener("submit", function (e) { e.preventDefault(); var v = input.value; input.value = ""; autosize(); ask(v); });
  input.addEventListener("keydown", function (e) { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); } });
  function autosize() { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 120) + "px"; }
  input.addEventListener("input", autosize);

  // Best-effort cleanup so a closed tab doesn't leave the session in server memory.
  window.addEventListener("pagehide", function () {
    if (state.sid && navigator.sendBeacon) {
      try { navigator.sendBeacon(base + "/api/end", new Blob([JSON.stringify({ session_id: state.sid })], { type: "application/json" })); } catch (e) {}
    }
  });

  // ---------- configuration / branding ----------
  function applyBranding(b) {
    var s = host.style;
    s.setProperty("--primary", b.primary_color); s.setProperty("--accent", b.accent_color);
    s.setProperty("--text", b.text_color); s.setProperty("--bg", b.background_color);
    s.setProperty("--font", b.font_family);
    title.textContent = b.name; tagline.textContent = b.tagline;
    launcherLabel.textContent = b.launcher_label;
    wrap.classList.toggle("left", b.position === "left");
    document.title = document.title || b.name;
  }
  api("/api/config").then(function (r) {
    if (r.status !== 200) return;
    state.cfg = r.body; applyBranding(r.body.branding);
    if (r.body.demo_notice) { demo.textContent = r.body.demo_notice; demo.classList.remove("hidden"); }
  }, function () { /* the first message will surface a connection error with a retry */ })
  .then(function () {
    if (mode === "page" || (script && script.dataset.open === "true")) setOpen(true);
  });
  window.TrulyWidget = { open: function () { setOpen(true); }, close: function () { setOpen(false); } };
})();
