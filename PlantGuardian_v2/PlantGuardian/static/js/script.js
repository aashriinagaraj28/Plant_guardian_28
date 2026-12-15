(function () {
  "use strict";
  var NS = "http://www.w3.org/2000/svg";

  function el(name, attrs, text) {
    var n = document.createElementNS(NS, name);
    for (var k in attrs) n.setAttribute(k, attrs[k]);
    if (text != null) n.textContent = text;
    return n;
  }

  // Lightweight SVG charts (no external library needed)
  function drawChart(host) {
    var cfg;
    try { cfg = JSON.parse(host.getAttribute("data-chart")); } catch (e) { return; }
    var labels = cfg.labels || [], values = (cfg.series[0] || {}).values || [];
    if (!labels.length) return;
    var W = 560, H = 220, L = 34, R = 10, T = 12, B = 34, max = cfg.max || 100;
    var svg = el("svg", { viewBox: "0 0 " + W + " " + H, "class": "chart-svg", "aria-hidden": "true", preserveAspectRatio: "xMidYMid meet" });
    function y(v) { return T + (H - T - B) * (1 - v / max); }
    [0, 25, 50, 75, 100].forEach(function (g) {
      var gv = g * max / 100;
      svg.appendChild(el("line", { x1: L, x2: W - R, y1: y(gv), y2: y(gv), stroke: "#e8eee9" }));
      svg.appendChild(el("text", { x: L - 6, y: y(gv) + 3, "text-anchor": "end", "font-size": 9, fill: "#89958d" }, String(Math.round(gv))));
    });
    var n = labels.length, slot = (W - L - R) / n;
    function color(v) { return v >= 70 ? "#4f9a6a" : v >= 50 ? "#d9a441" : "#c8695c"; }
    function lab(i, x) {
      var t = labels[i]; if (t.length > 10 && cfg.type === "bar") t = t.slice(0, 9) + "…";
      if (n > 8 && i % 2) return;
      svg.appendChild(el("text", { x: x, y: H - 14, "text-anchor": "middle", "font-size": 9, fill: "#65746b" }, t));
    }
    if (cfg.type === "bar") {
      var bw = Math.min(34, slot * 0.6);
      values.forEach(function (v, i) {
        var x = L + slot * i + slot / 2, top = y(v);
        svg.appendChild(el("rect", { x: x - bw / 2, y: top, width: bw, height: y(0) - top, rx: 5, fill: color(v) }));
        svg.appendChild(el("text", { x: x, y: top - 4, "text-anchor": "middle", "font-size": 9, "font-weight": 700, fill: "#245b43" }, String(v)));
        lab(i, x);
      });
    } else {
      var pts = values.map(function (v, i) { return [L + slot * i + slot / 2, y(v), v]; });
      svg.appendChild(el("polyline", { points: pts.map(function (p) { return p[0] + "," + p[1]; }).join(" "), fill: "none", stroke: "#367b59", "stroke-width": 2.5, "stroke-linejoin": "round" }));
      pts.forEach(function (p, i) {
        svg.appendChild(el("circle", { cx: p[0], cy: p[1], r: 4, fill: color(p[2]), stroke: "#fff", "stroke-width": 1.5 }));
        svg.appendChild(el("text", { x: p[0], y: p[1] - 9, "text-anchor": "middle", "font-size": 9, "font-weight": 700, fill: "#245b43" }, String(p[2])));
        lab(i, p[0]);
      });
    }
    host.appendChild(svg);
  }

  document.addEventListener("DOMContentLoaded", function () {
    // Mobile menu
    var menu = document.getElementById("menuBtn"), sidebar = document.getElementById("sidebar");
    if (menu && sidebar) {
      menu.addEventListener("click", function () {
        var open = sidebar.classList.toggle("open");
        menu.setAttribute("aria-expanded", open ? "true" : "false");
      });
      document.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && sidebar.classList.contains("open")) { sidebar.classList.remove("open"); menu.setAttribute("aria-expanded", "false"); menu.focus(); }
      });
    }

    // Charts
    document.querySelectorAll("[data-chart]").forEach(drawChart);

    // Photo preview + file name
    var input = document.getElementById("plantImage"), preview = document.getElementById("imagePreview"), nameEl = document.getElementById("uploadName");
    if (input && preview) {
      input.addEventListener("change", function () {
        var f = input.files && input.files[0];
        if (!f) { preview.hidden = true; return; }
        if (f.size > 10 * 1024 * 1024) { alert("That photo is larger than 10 MB. Choose a smaller one."); input.value = ""; preview.hidden = true; return; }
        if (preview.dataset.url) URL.revokeObjectURL(preview.dataset.url);
        preview.dataset.url = URL.createObjectURL(f);
        preview.src = preview.dataset.url; preview.hidden = false;
        if (nameEl) nameEl.textContent = f.name;
      });
    }

    // Confirm dangerous actions (no inline handlers: strict CSP)
    document.querySelectorAll("form[data-confirm]").forEach(function (f) {
      f.addEventListener("submit", function (e) { if (!window.confirm(f.getAttribute("data-confirm"))) e.preventDefault(); });
    });

    // Print
    document.querySelectorAll("[data-print]").forEach(function (b) { b.addEventListener("click", function () { window.print(); }); });

    // Prevent double submits
    document.querySelectorAll("form[data-busy]").forEach(function (f) {
      f.addEventListener("submit", function (e) {
        if (e.defaultPrevented) return;
        var btn = f.querySelector("button[type=submit]");
        if (!btn || btn.disabled) return;
        setTimeout(function () {
          btn.disabled = true; btn.dataset.label = btn.textContent;
          btn.textContent = f.getAttribute("data-busy-text") || "Saving…";
        }, 0);
      });
    });
    window.addEventListener("pageshow", function (e) {
      if (e.persisted) document.querySelectorAll("button[data-label]").forEach(function (b) { b.disabled = false; b.textContent = b.dataset.label; });
    });

    // Hide species/pot fields when a saved plant is chosen
    [["vacPlant", "vacCustom"], ["insPlant", "insCustom"]].forEach(function (pair) {
      var sel = document.getElementById(pair[0]), box = document.getElementById(pair[1]);
      if (!sel || !box) return;
      function sync() { box.hidden = !!sel.value; }
      sel.addEventListener("change", sync); sync();
    });
  });
})();
