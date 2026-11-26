/* SitingDash progressive enhancement: theme toggle, filters, notes. All content is in the static HTML. */
(function () {
  "use strict";
  var root = document.documentElement;
  // Theme toggle (default: saved choice, else prefers-color-scheme; set by the inline head script)
  var btn = document.getElementById("theme-toggle");
  function label() {
    var t = root.getAttribute("data-theme") === "terminal" ? "terminal" : "civic";
    if (!btn) return;
    btn.querySelector(".tt-label").textContent = "Theme: " + (t === "terminal" ? "Terminal" : "Civic");
    btn.setAttribute("aria-pressed", t === "terminal" ? "true" : "false");
    btn.title = "Switch to " + (t === "terminal" ? "Civic (light)" : "Terminal (dark)") + " theme";
  }
  if (btn) {
    btn.hidden = false;
    label();
    btn.addEventListener("click", function () {
      var next = root.getAttribute("data-theme") === "terminal" ? "civic" : "terminal";
      root.setAttribute("data-theme", next);
      try { localStorage.setItem("sd-theme", next); } catch (e) {}
      label();
    });
  }

  // Filters (county pages only)
  var bar = document.getElementById("toolbar");
  if (!bar) return;
  bar.hidden = false;
  var boxes = bar.querySelectorAll("input[data-filter-class]");
  var q = document.getElementById("q");
  var status = document.getElementById("filter-status");
  var rows = document.querySelectorAll("table.data[data-section] tbody tr");
  function apply() {
    var on = {};
    boxes.forEach(function (b) { on[b.getAttribute("data-filter-class")] = b.checked; });
    var term = (q.value || "").trim().toLowerCase();
    var shown = 0;
    rows.forEach(function (tr) {
      var ok = on[tr.getAttribute("data-class")] !== false && (!term || tr.textContent.toLowerCase().indexOf(term) !== -1);
      tr.classList.toggle("hidden-by-filter", !ok);
      if (ok) shown++;
    });
    status.textContent = shown === rows.length ? "" : "Showing " + shown + " of " + rows.length + " records";
  }
  boxes.forEach(function (b) { b.addEventListener("change", apply); });
  q.addEventListener("input", apply);
  var nt = document.getElementById("notes-toggle");
  nt.addEventListener("click", function () {
    var open = nt.getAttribute("aria-pressed") !== "true";
    document.querySelectorAll("table.data[data-section] details.notes").forEach(function (d) { d.open = open; });
    nt.setAttribute("aria-pressed", open ? "true" : "false");
    nt.textContent = open ? "Collapse all notes" : "Expand all notes";
  });
})();
