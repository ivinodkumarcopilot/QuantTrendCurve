// Market Activity page: FII/DII activity + F&O ban list.
QTC.registerView("market", () => {
  const { api, el } = QTC;

  const inr = (v) => v == null ? "—" : "₹" + Math.round(v).toLocaleString("en-IN") + " cr";

  function renderFiiDii(d) {
    const body = el("fiidii-body");
    if (!d || (!d.fii && !d.dii)) { body.innerHTML = `<div class="overlay">No data — try Refresh.</div>`; return; }
    el("fiidii-date").textContent = d.date ? `· ${d.date}` : "";
    const row = (label, r) => {
      if (!r) return `<tr><td>${label}</td><td colspan="3" class="muted-meta">no data</td></tr>`;
      const cls = r.net >= 0 ? "pos" : "neg";
      const sign = r.net >= 0 ? "+" : "";
      return `<tr>
        <td class="lbl">${label}</td>
        <td>${inr(r.buy)}</td>
        <td>${inr(r.sell)}</td>
        <td class="net ${cls}">${sign}${inr(r.net)}</td>
      </tr>`;
    };
    body.innerHTML = `<table class="fiidii-tbl">
      <tr class="hd"><th></th><th>Buy</th><th>Sell</th><th>Net</th></tr>
      ${row("FII / FPI", d.fii)}
      ${row("DII", d.dii)}
    </table>`;
  }

  function renderBan(d) {
    const body = el("ban-body");
    el("ban-date").textContent = d && d.date ? `· ${d.date}` : "";
    if (!d || !d.count) { body.innerHTML = `<div class="overlay">No stocks in F&O ban today. 🎉</div>`; return; }
    body.innerHTML = `<div class="ban-count">${d.count} stock${d.count > 1 ? "s" : ""} banned</div>
      <ul class="ban-list">${d.stocks.map((s) =>
        `<li><span class="sym">${s.symbol}</span><span class="name">${s.company_name || ""}</span></li>`).join("")}</ul>`;
  }

  async function load() {
    el("fiidii-body").innerHTML = `<div class="overlay">Loading…</div>`;
    el("ban-body").innerHTML = `<div class="overlay">Loading…</div>`;
    try { renderFiiDii(await api("/market/fii-dii")); }
    catch (e) { el("fiidii-body").innerHTML = `<div class="overlay err">Failed: ${e.message}</div>`; }
    try { renderBan(await api("/market/fno-ban")); }
    catch (e) { el("ban-body").innerHTML = `<div class="overlay err">Failed: ${e.message}</div>`; }
  }

  el("market-refresh").addEventListener("click", load);
  load();
});
