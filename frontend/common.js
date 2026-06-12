// Shared utilities + view router. Exposes a global `QTC`.
window.QTC = (() => {
  const API = window.QTC_CONFIG.API_BASE;
  const views = {}; // name -> { initialized, init() }
  const demoListeners = [];

  // Demo mode: when on, built-in sample (demo) strategies are shown. Persisted.
  let demo = localStorage.getItem("qtc_demo");
  demo = demo === null ? true : demo === "1"; // default ON for first run
  const isDemo = () => demo;
  const demoQS = () => `demo=${demo ? 1 : 0}`;
  const onDemoChange = (fn) => demoListeners.push(fn);

  async function api(path) {
    const res = await fetch(`${API}${path}`);
    if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
    return res.json();
  }

  const fmt = (n, d = 2) =>
    n == null ? "—" : Number(n).toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });

  const debounce = (fn, ms) => {
    let t;
    return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
  };

  const el = (id) => document.getElementById(id);

  // Minimal, safe-ish markdown -> HTML for strategy docs (headings, bold, code, lists, paragraphs).
  function mdToHtml(md) {
    const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    const lines = esc(md).split("\n");
    let html = "", inList = false;
    const inline = (t) =>
      t.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
       .replace(/`(.+?)`/g, "<code>$1</code>");
    for (let raw of lines) {
      const line = raw.trimEnd();
      if (/^#{1,6}\s/.test(line)) {
        if (inList) { html += "</ul>"; inList = false; }
        const lvl = line.match(/^#+/)[0].length;
        html += `<h${lvl}>${inline(line.replace(/^#+\s/, ""))}</h${lvl}>`;
      } else if (/^[-*]\s/.test(line)) {
        if (!inList) { html += "<ul>"; inList = true; }
        html += `<li>${inline(line.replace(/^[-*]\s/, ""))}</li>`;
      } else if (line === "") {
        if (inList) { html += "</ul>"; inList = false; }
      } else {
        if (inList) { html += "</ul>"; inList = false; }
        html += `<p>${inline(line)}</p>`;
      }
    }
    if (inList) html += "</ul>";
    return html;
  }

  function registerView(name, initFn) {
    views[name] = { initialized: false, init: initFn };
  }

  function show(name) {
    document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
    document.querySelectorAll(".nav-link").forEach((b) => b.classList.toggle("active", b.dataset.view === name));
    el(`view-${name}`).classList.add("active");
    const v = views[name];
    if (v && !v.initialized) { v.initialized = true; v.init(); }
  }

  function renderDemoToggle() {
    const btn = el("demo-toggle");
    if (btn) btn.classList.toggle("on", demo);
  }

  function boot() {
    el("nav-status") && (el("nav-status").textContent = "");
    document.querySelectorAll(".nav-link").forEach((b) =>
      b.addEventListener("click", () => show(b.dataset.view))
    );
    const toggle = el("demo-toggle");
    if (toggle) {
      toggle.addEventListener("click", () => {
        demo = !demo;
        localStorage.setItem("qtc_demo", demo ? "1" : "0");
        renderDemoToggle();
        demoListeners.forEach((fn) => fn(demo));
      });
      renderDemoToggle();
    }
    show("charts"); // default
  }

  return { API, api, fmt, debounce, el, mdToHtml, registerView, show, boot,
           isDemo, demoQS, onDemoChange };
})();
