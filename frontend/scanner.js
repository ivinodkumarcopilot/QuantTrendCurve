// Scanner page: run all strategies across the universe -> green/red matrix + score.
QTC.registerView("scanner", () => {
  const { api, el, fmt } = QTC;
  const runBtn = el("scan-run");
  const indexSel = el("scan-index");
  const statusEl = el("scan-status");
  const wrap = el("scan-table-wrap");
  const weightsToggle = el("weights-toggle");
  const weightsPanel = el("weights-panel");
  const searchEl = el("scan-search");

  let strategies = [];      // [{id,name,weight,category}]
  let rows = [];            // scan rows from API
  let weights = {};         // id -> weight (client-editable, seeded from API)
  let sort = { key: "score", dir: -1 };
  let filter = "";          // client-side stock filter

  // Weighted % of criteria met, recomputed client-side so weight edits are live.
  // Indeterminate (null) results are excluded from numerator and denominator.
  function computeScore(states) {
    let num = 0, den = 0, evaluated = 0;
    for (const st of strategies) {
      const s = states[st.id];
      const w = Number(weights[st.id]) || 0;
      if (s === "green") { num += w; den += w; evaluated++; }
      else if (s === "red") { den += w; evaluated++; }
      // blue, na -> excluded
    }
    return { score: den > 0 ? +(100 * num / den).toFixed(1) : null, evaluated };
  }

  function fmtVal(v) {
    if (v === null || v === undefined) return "—";
    return Number.isInteger(v) ? v.toLocaleString("en-IN") : v.toFixed(2);
  }

  function cell(state, v) {
    const val = fmtVal(v);
    if (state === "green") return `<td class="cell"><span class="box pass" title="Green · ${val}">${val}</span></td>`;
    if (state === "red")   return `<td class="cell"><span class="box fail" title="Red · ${val}">${val}</span></td>`;
    if (state === "blue")  return `<td class="cell"><span class="box neutral" title="Neutral · ${val}">${val}</span></td>`;
    return `<td class="cell"><span class="box na" title="Not enough data">—</span></td>`;
  }

  function scoreClass(s) {
    if (s == null) return "na";
    if (s >= 70) return "hi";
    if (s >= 40) return "mid";
    return "lo";
  }

  function fundCell(v) {
    const cls = v == null ? "na" : v >= 70 ? "hi" : v >= 40 ? "mid" : "lo";
    return `<td class="fund ${cls}" title="Fundamental score${v == null ? " (run fetch_fundamentals.py)" : ""}">${v == null ? "—" : v}</td>`;
  }

  function renderTable() {
    if (!rows.length) { wrap.innerHTML = `<div class="overlay">No results.</div>`; return; }
    const f = filter.toLowerCase();
    const matched = f
      ? rows.filter((r) => r.symbol.toLowerCase().includes(f) || (r.company_name || "").toLowerCase().includes(f))
      : rows;
    if (!matched.length) { wrap.innerHTML = `<div class="overlay">No stocks match “${filter}”.</div>`; return; }
    const enriched = matched.map((row) => {
      const { score, evaluated } = computeScore(row.results);
      return { ...row, _score: score, _evaluated: evaluated };
    });
    const dir = sort.dir;
    enriched.sort((a, b) => {
      if (sort.key === "symbol") return dir * a.symbol.localeCompare(b.symbol);
      if (sort.key === "score") return dir * ((a._score ?? -1) - (b._score ?? -1));
      if (sort.key === "fundamental") return dir * ((a.fundamental ?? -1) - (b.fundamental ?? -1));
      // per-strategy column: green > red > blue > n/a
      const rank = (s) => ({ green: 3, red: 2, blue: 1 }[s] || 0);
      return dir * (rank(a.results[sort.key]) - rank(b.results[sort.key]));
    });

    const head = `
      <tr>
        <th class="sticky-col sortable" data-key="symbol">Stock</th>
        ${strategies.map((s) => `<th class="rot sortable" data-key="${s.id}" title="${s.name} (weight ${weights[s.id]})">
            <span>${s.name}</span></th>`).join("")}
        <th class="sortable fund-col" data-key="fundamental" title="Fundamental score 0–100">Fund.</th>
        <th class="sortable score-col" data-key="score">Score</th>
      </tr>`;

    const body = enriched.map((row) => `
      <tr>
        <td class="sticky-col stock">
          <div class="sym ${row.fno_ban ? "banned" : ""}" title="${row.fno_ban ? "In F&O ban (OI > 95% of MWPL)" : ""}">${row.symbol}${row.fno_ban ? " ⛔" : ""}</div>
          <div class="name">${row.company_name || ""}</div>
        </td>
        ${strategies.map((s) => cell(row.results[s.id], row.values ? row.values[s.id] : null)).join("")}
        ${fundCell(row.fundamental)}
        <td class="score ${scoreClass(row._score)}">
          ${row._score == null ? "—" : row._score}
          <span class="evald">${row._evaluated}/${strategies.length}</span>
        </td>
      </tr>`).join("");

    wrap.innerHTML = `<table id="scan-table"><thead>${head}</thead><tbody>${body}</tbody></table>`;

    wrap.querySelectorAll("th.sortable").forEach((th) =>
      th.addEventListener("click", () => {
        const key = th.dataset.key;
        if (sort.key === key) sort.dir *= -1; else sort = { key, dir: key === "symbol" ? 1 : -1 };
        renderTable();
      }));
  }

  function renderWeights() {
    weightsPanel.innerHTML = strategies.map((s) =>
      `<label class="weight-item">
         <span>${s.name}</span>
         <input type="number" step="0.5" min="0" data-id="${s.id}" value="${weights[s.id]}" />
       </label>`).join("") +
      `<button id="weights-reset" class="ghost">Reset to defaults</button>`;
    weightsPanel.querySelectorAll("input[data-id]").forEach((inp) =>
      inp.addEventListener("input", () => {
        weights[inp.dataset.id] = parseFloat(inp.value) || 0;
        renderTable();
      }));
    el("weights-reset").addEventListener("click", () => {
      strategies.forEach((s) => (weights[s.id] = s.weight));
      renderWeights(); renderTable();
    });
  }

  async function runScan() {
    runBtn.disabled = true;
    statusEl.textContent = "Scanning…";
    wrap.innerHTML = `<div class="overlay loading">Running strategies across the universe…</div>`;
    try {
      const data = await api(`/scan?index=${encodeURIComponent(indexSel.value)}&${QTC.demoQS()}`);
      strategies = data.strategies;
      rows = data.rows;
      if (!strategies.length) {
        wrap.innerHTML = `<div class="overlay">No strategies to run. Turn on <b>Demo mode</b> (top-right) to use the built-in samples, or publish strategies to <code>backend/strategies/</code>.</div>`;
        weightsPanel.hidden = true;
        statusEl.textContent = "";
        return;
      }
      if (!Object.keys(weights).length || weightsToggle.dataset.dirty !== "1")
        strategies.forEach((s) => (weights[s.id] = s.weight));
      renderWeights();
      renderTable();
      const last = rows[0] ? rows[0].last_date : "—";
      statusEl.textContent = `${data.count} stocks · ${strategies.length} strategies · data as of ${last}`;
    } catch (e) {
      wrap.innerHTML = `<div class="overlay err">Scan failed: ${e.message}</div>`;
      statusEl.textContent = "";
    } finally { runBtn.disabled = false; }
  }

  runBtn.addEventListener("click", runScan);
  searchEl.addEventListener("input", (e) => {
    filter = e.target.value.trim();
    if (rows.length) renderTable();
  });
  weightsToggle.addEventListener("click", () => {
    weightsPanel.hidden = !weightsPanel.hidden;
    weightsToggle.dataset.dirty = "1";
  });

  // Demo toggle invalidates the current result set (different strategy columns).
  QTC.onDemoChange(() => {
    strategies = []; rows = []; weights = {};
    weightsToggle.dataset.dirty = "";
    weightsPanel.hidden = true; weightsPanel.innerHTML = "";
    statusEl.textContent = "";
    wrap.innerHTML = `<div class="overlay">Demo mode changed — click <b>Run Scan</b> to re-evaluate.</div>`;
  });
});
