// Charts page: searchable stock list + price chart with SMA/volume.
QTC.registerView("charts", () => {
  const { api, fmt, debounce, el } = QTC;

  const state = {
    stocks: [], index: "", search: "", selected: null,
    prices: [], range: "1Y", chartType: "candlestick",
    show: { 50: true, 200: true, volume: true },
  };
  let chart, mainSeries, volSeries, sma50Series, sma200Series;

  const els = {
    search: el("search"), tabs: el("index-tabs"), list: el("stock-list"),
    count: el("stock-count"), name: el("stock-name"), meta: el("stock-meta"),
    quote: el("quote-block"), chart: el("chart"), empty: el("chart-empty"),
    loading: el("chart-loading"),
    rangeGroup: el("range-group"), typeGroup: el("type-group"), maGroup: el("ma-group"),
  };

  function setStatus(msg, isErr = false) {
    const m = el("status-msg");
    m.textContent = msg; m.className = isErr ? "err" : "";
  }

  async function loadStocks() {
    const params = new URLSearchParams();
    if (state.index) params.set("index", state.index);
    if (state.search) params.set("search", state.search);
    try {
      state.stocks = await api(`/stocks?${params.toString()}`);
      renderList();
    } catch (e) {
      setStatus(`Cannot reach backend — is the API running? (${e.message})`, true);
      els.list.innerHTML = `<li class="empty">Backend not reachable.<br>Run: uvicorn main:app --port 8000</li>`;
    }
  }

  function renderList() {
    els.count.textContent = `${state.stocks.length} stocks`;
    if (!state.stocks.length) { els.list.innerHTML = `<li class="empty">No matches.</li>`; return; }
    els.list.innerHTML = state.stocks.map((s) =>
      `<li data-symbol="${s.symbol}" class="${s.symbol === state.selected ? "active" : ""}">
         <div class="sym">${s.symbol}</div>
         <div class="name">${s.company_name || ""}</div>
       </li>`).join("");
  }

  async function selectStock(symbol) {
    state.selected = symbol;
    renderList();
    const stock = state.stocks.find((s) => s.symbol === symbol);
    els.name.textContent = stock ? stock.company_name || symbol : symbol;
    els.meta.textContent = stock ? `${symbol} · ${stock.industry || ""} · ${(stock.indices || []).join(", ")}` : symbol;
    els.empty.hidden = true; els.loading.hidden = false;
    try {
      const data = await api(`/stocks/${symbol}/prices`);
      state.prices = data.prices || [];
      renderChart();
      loadQuote(symbol);
      setStatus(`${data.count} daily bars loaded for ${symbol}`);
    } catch (e) {
      setStatus(`Failed to load prices for ${symbol}: ${e.message}`, true);
    } finally { els.loading.hidden = true; }
  }

  async function loadQuote(symbol) {
    try {
      const q = await api(`/stocks/${symbol}/quote`);
      const last = state.prices.length ? state.prices[state.prices.length - 1].close : null;
      const price = q.price ?? last, prev = q.previous_close;
      let changeHtml = "";
      if (price != null && prev != null) {
        const diff = price - prev, pct = (diff / prev) * 100;
        const dir = diff >= 0 ? "up" : "down", sign = diff >= 0 ? "+" : "";
        changeHtml = `<div class="quote-change ${dir}">${sign}${fmt(diff)} (${sign}${fmt(pct)}%)</div>`;
      }
      els.quote.innerHTML = `<div class="quote-price">₹${fmt(price)}</div>${changeHtml}`;
    } catch { els.quote.innerHTML = ""; }
  }

  function rangeStartDate() {
    if (state.range === "MAX" || !state.prices.length) return null;
    const last = new Date(state.prices[state.prices.length - 1].date);
    const d = new Date(last);
    ({ "1M": () => d.setMonth(d.getMonth() - 1), "6M": () => d.setMonth(d.getMonth() - 6),
       "1Y": () => d.setFullYear(d.getFullYear() - 1), "5Y": () => d.setFullYear(d.getFullYear() - 5) }[state.range] || (() => {}))();
    return d;
  }
  function visiblePrices() {
    const start = rangeStartDate();
    if (!start) return state.prices;
    const s = start.toISOString().slice(0, 10);
    return state.prices.filter((p) => p.date >= s);
  }
  function sma(prices, period) {
    const out = []; let sum = 0;
    for (let i = 0; i < prices.length; i++) {
      sum += prices[i].close;
      if (i >= period) sum -= prices[i - period].close;
      if (i >= period - 1) out.push({ time: prices[i].date, value: +(sum / period).toFixed(2) });
    }
    return out;
  }

  function initChart() {
    chart = LightweightCharts.createChart(els.chart, {
      layout: { background: { color: "#0e1117" }, textColor: "#8b949e" },
      grid: { vertLines: { color: "#1c2230" }, horzLines: { color: "#1c2230" } },
      rightPriceScale: { borderColor: "#2a3140" },
      timeScale: { borderColor: "#2a3140", timeVisible: false },
      crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
      autoSize: true,
    });
  }
  function clearSeries() {
    [mainSeries, volSeries, sma50Series, sma200Series].forEach((s) => s && chart.removeSeries(s));
    mainSeries = volSeries = sma50Series = sma200Series = null;
  }
  function renderChart() {
    if (!chart) initChart();
    clearSeries();
    const data = visiblePrices();
    if (!data.length) return;
    if (state.chartType === "candlestick") {
      mainSeries = chart.addCandlestickSeries({ upColor: "#26a69a", downColor: "#ef5350",
        borderVisible: false, wickUpColor: "#26a69a", wickDownColor: "#ef5350" });
      mainSeries.setData(data.map((p) => ({ time: p.date, open: p.open, high: p.high, low: p.low, close: p.close })));
    } else {
      mainSeries = chart.addLineSeries({ color: "#2f81f7", lineWidth: 2 });
      mainSeries.setData(data.map((p) => ({ time: p.date, value: p.close })));
    }
    if (state.show.volume) {
      volSeries = chart.addHistogramSeries({ priceFormat: { type: "volume" }, priceScaleId: "vol" });
      chart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
      volSeries.setData(data.map((p) => ({ time: p.date, value: p.volume || 0,
        color: p.close >= p.open ? "rgba(38,166,154,.45)" : "rgba(239,83,80,.45)" })));
    }
    const startStr = data[0].date;
    if (state.show[50]) {
      sma50Series = chart.addLineSeries({ color: "#f5a623", lineWidth: 1.5, priceLineVisible: false });
      sma50Series.setData(sma(state.prices, 50).filter((d) => d.time >= startStr));
    }
    if (state.show[200]) {
      sma200Series = chart.addLineSeries({ color: "#bd5cff", lineWidth: 1.5, priceLineVisible: false });
      sma200Series.setData(sma(state.prices, 200).filter((d) => d.time >= startStr));
    }
    chart.timeScale().fitContent();
  }

  els.search.addEventListener("input", debounce((e) => { state.search = e.target.value.trim(); loadStocks(); }, 200));
  els.tabs.addEventListener("click", (e) => {
    const btn = e.target.closest(".tab"); if (!btn) return;
    [...els.tabs.children].forEach((b) => b.classList.remove("active"));
    btn.classList.add("active"); state.index = btn.dataset.index; loadStocks();
  });
  els.list.addEventListener("click", (e) => {
    const li = e.target.closest("li[data-symbol]"); if (li) selectStock(li.dataset.symbol);
  });
  els.rangeGroup.addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    [...els.rangeGroup.children].forEach((x) => x.classList.remove("active"));
    b.classList.add("active"); state.range = b.dataset.range; renderChart();
  });
  els.typeGroup.addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    [...els.typeGroup.children].forEach((x) => x.classList.remove("active"));
    b.classList.add("active"); state.chartType = b.dataset.type; renderChart();
  });
  els.maGroup.addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    const key = b.dataset.ma === "volume" ? "volume" : Number(b.dataset.ma);
    state.show[key] = !state.show[key]; b.classList.toggle("active", state.show[key]); renderChart();
  });

  el("api-label").textContent = QTC.API;
  setStatus("Connecting to backend…");
  loadStocks();
});
