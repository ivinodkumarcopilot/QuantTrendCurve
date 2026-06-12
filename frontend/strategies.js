// Strategies page: sidebar list of strategy names + documentation detail.
QTC.registerView("strategies", () => {
  const { api, el, mdToHtml } = QTC;
  const listEl = el("strat-list");
  const countEl = el("strat-count");
  const docEl = el("strat-doc");
  const searchEl = el("strat-search");
  let all = [], selected = null;

  function render(filter = "") {
    const f = filter.toLowerCase();
    const items = all.filter((s) =>
      !f || (s.name || "").toLowerCase().includes(f) || (s.category || "").toLowerCase().includes(f));
    countEl.textContent = `${items.length} strategies`;
    if (!items.length) {
      listEl.innerHTML = all.length
        ? `<li class="empty">No matches.</li>`
        : `<li class="empty">No strategies published yet.<br>Turn on <b>Demo mode</b> to see the built-in samples.</li>`;
      return;
    }
    listEl.innerHTML = items.map((s) =>
      `<li data-id="${s.id}" class="${s.id === selected ? "active" : ""}">
         <div class="sym">${s.name}</div>
         <div class="name">${s.category || ""} · weight ${s.weight}</div>
       </li>`).join("");
  }

  async function showDoc(id) {
    selected = id; render(searchEl.value.trim());
    docEl.innerHTML = `<div class="overlay">Loading…</div>`;
    try {
      const s = await api(`/strategies/${id}`);
      docEl.innerHTML = `
        <div class="doc-head">
          <span class="pill">${s.category || "—"}</span>
          <span class="pill weight">Weight ${s.weight}</span>
          <span class="pill id">${s.id}</span>
        </div>
        ${mdToHtml(s.documentation || "_No documentation provided._")}`;
      docEl.scrollTop = 0;
    } catch (e) {
      docEl.innerHTML = `<div class="overlay err">Failed to load: ${e.message}</div>`;
    }
  }

  listEl.addEventListener("click", (e) => {
    const li = e.target.closest("li[data-id]"); if (li) showDoc(li.dataset.id);
  });
  searchEl.addEventListener("input", (e) => render(e.target.value.trim()));

  async function load() {
    try {
      all = await api(`/strategies?${QTC.demoQS()}`);
      if (selected && !all.some((s) => s.id === selected)) {
        selected = null;
        docEl.innerHTML = `<div class="overlay">Select a strategy to read its documentation.</div>`;
      }
      render(searchEl.value.trim());
    } catch (e) {
      listEl.innerHTML = `<li class="empty">Could not load strategies: ${e.message}</li>`;
    }
  }

  QTC.onDemoChange(load);
  load();
});
