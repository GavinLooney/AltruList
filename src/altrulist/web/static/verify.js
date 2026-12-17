(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var listingId = null, count = 0;
  function el(t, c, x) { var n = document.createElement(t); if (c) n.className = c; if (x != null) n.textContent = x; return n; }
  function post(path, body) {
    return fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .then(function (r) { return r.json().then(function (j) { return { status: r.status, body: j }; }); });
  }
  var TYPES = [["credential", "Credential or certification"], ["nonprofit_experience", "Nonprofit client experience"],
               ["specialty", "Specialty or service"], ["service_area", "Service area"], ["leadership", "Leadership / team"]];
  function addItem() {
    if (count >= 5) return; count++;
    var box = el("div", "item");
    var sel = document.createElement("select");
    TYPES.forEach(function (t) { var o = el("option", null, t[1]); o.value = t[0]; sel.appendChild(o); });
    var v = document.createElement("input"); v.type = "text"; v.maxLength = 300; v.placeholder = "What you are claiming (e.g. CFRE certified lead consultant)";
    var u = document.createElement("input"); u.type = "url"; u.maxLength = 300; u.placeholder = "Public link that shows it (https://…)";
    [["Type", sel], ["Description", v], ["Evidence link", u]].forEach(function (p) { var l = el("label", null, p[0]); l.appendChild(p[1]); box.appendChild(l); });
    $("items").appendChild(box);
  }
  var timer = null;
  $("q").addEventListener("input", function () {
    clearTimeout(timer);
    timer = setTimeout(function () {
      post("/api/verification/lookup", { q: $("q").value }).then(function (r) {
        var ul = $("matches"); ul.textContent = "";
        ((r.body && r.body.matches) || []).forEach(function (m) {
          var li = el("li"); var b = el("button", null, m.name + (m.location ? " (" + m.location + ")" : "")); b.type = "button";
          b.addEventListener("click", function () { listingId = m.id; $("chosen").textContent = "Selected: " + m.name; ul.textContent = ""; });
          li.appendChild(b); ul.appendChild(li);
        });
      });
    }, 250);
  });
  $("add").addEventListener("click", addItem);
  $("f").addEventListener("submit", function (e) {
    e.preventDefault();
    var msg = $("msg"); msg.className = "note"; msg.textContent = "";
    if (!listingId) { msg.className = "note err"; msg.textContent = "Find and select your listing first."; return; }
    var items = Array.prototype.map.call($("items").children, function (b) {
      var f = b.querySelectorAll("select,input");
      return { field: f[0].value, value: f[1].value, evidence_url: f[2].value };
    }).filter(function (i) { return i.value || i.evidence_url; });
    post("/api/verification/apply", { listing_id: listingId, email: $("email").value, items: items }).then(function (r) {
      msg.className = "note " + (r.status === 200 ? "ok" : "err");
      msg.textContent = (r.body && r.body.message) || "Something went wrong.";
      if (r.status === 200) $("go").disabled = true;
    }, function () { msg.className = "note err"; msg.textContent = "Couldn't reach AltruList. Try again."; });
  });
  addItem();
})();
