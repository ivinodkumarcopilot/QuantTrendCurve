"""FastAPI backend for QuantTrendCurve.

Endpoints (the frontend's contract)
-----------------------------------
GET  /api/health                       -> service + data status
GET  /api/indices                      -> available index filters + counts
GET  /api/stocks?index=&search=        -> stock list for the left sidebar
GET  /api/stocks/{symbol}              -> single stock metadata
GET  /api/stocks/{symbol}/prices       -> OHLCV history for the chart
GET  /api/stocks/{symbol}/quote        -> latest delayed quote (live-ish)
POST /api/refresh?symbol=              -> trigger a realtime refresh

Run:  uvicorn main:app --reload --port 8000
Docs: http://localhost:8000/docs
"""
from __future__ import annotations

from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

import db
import fetch_realtime
import fno_ban
import strategy_engine
from yahoo import fetch_quote

app = FastAPI(title="QuantTrendCurve API", version="0.1.0")

# Allow the desktop/web frontend (any localhost origin) to call the API.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

INDEX_LABELS = {
    "NIFTY_50": "Nifty 50",
    "NIFTY_NEXT_50": "Nifty Next 50",
    "NIFTY_200": "Nifty 200",
}


@app.on_event("startup")
def _startup() -> None:
    db.init_db()


@app.get("/api/health")
def health():
    stocks = db.list_stocks()
    return {
        "status": "ok",
        "stocks": len(stocks),
        "last_backfill": db.get_meta("last_backfill"),
        "last_realtime_refresh": db.get_meta("last_realtime_refresh"),
    }


@app.get("/api/indices")
def indices():
    stocks = db.list_stocks()
    out = []
    for key, label in INDEX_LABELS.items():
        count = sum(1 for s in stocks if key in s["indices"])
        out.append({"key": key, "label": label, "count": count})
    return out


@app.get("/api/stocks")
def stocks(
    index: Optional[str] = Query(None, description="e.g. NIFTY_50"),
    search: Optional[str] = Query(None, description="match company name or symbol"),
):
    return db.list_stocks(index=index, search=search)


@app.get("/api/stocks/{symbol}")
def stock(symbol: str):
    s = db.get_stock_by_symbol(symbol.upper())
    if not s:
        raise HTTPException(404, f"Unknown symbol: {symbol}")
    return s


@app.get("/api/stocks/{symbol}/prices")
def prices(
    symbol: str,
    start: Optional[str] = Query(None, description="YYYY-MM-DD"),
    end: Optional[str] = Query(None, description="YYYY-MM-DD"),
):
    s = db.get_stock_by_symbol(symbol.upper())
    if not s:
        raise HTTPException(404, f"Unknown symbol: {symbol}")
    bars = db.get_prices(symbol.upper(), start=start, end=end)
    return {"symbol": s["symbol"], "company_name": s["company_name"], "count": len(bars), "prices": bars}


@app.get("/api/stocks/{symbol}/quote")
def quote(symbol: str):
    s = db.get_stock_by_symbol(symbol.upper())
    if not s:
        raise HTTPException(404, f"Unknown symbol: {symbol}")
    q = fetch_quote(s["yahoo_ticker"])
    if not q:
        raise HTTPException(502, "Quote unavailable from Yahoo Finance")
    return q


@app.post("/api/fno-ban/refresh")
def refresh_fno_ban():
    banned = fno_ban.refresh_ban_list()
    return {"count": len(banned), "symbols": sorted(banned)}


# -- Market Activity page ---------------------------------------------------
@app.get("/api/market/fno-ban")
def market_fno_ban():
    import json as _json
    banned = fno_ban.refresh_ban_list()  # live, falls back to cache
    names = {s["symbol"].upper(): s["company_name"] for s in db.list_stocks()}
    raw = db.get_meta("fno_ban")
    date = _json.loads(raw).get("date") if raw else None
    return {
        "date": date,
        "count": len(banned),
        "stocks": [{"symbol": sym, "company_name": names.get(sym)} for sym in sorted(banned)],
    }


@app.get("/api/market/fii-dii")
def market_fii_dii():
    import market
    return market.refresh_fii_dii() or {"date": None, "fii": None, "dii": None}


@app.get("/api/stocks/{symbol}/fundamentals")
def stock_fundamentals(symbol: str):
    import json as _json
    s = db.get_stock_by_symbol(symbol.upper())
    if not s:
        raise HTTPException(404, f"Unknown symbol: {symbol}")
    f = db.get_fundamental(s["id"])
    if not f:
        raise HTTPException(404, "No fundamental data; run fetch_fundamentals.py")
    out = {"symbol": s["symbol"], "score": f["score"], "coverage": f["coverage"],
           "updated_at": f["updated_at"]}
    if f.get("data"):
        out.update(_json.loads(f["data"]))
    return out


@app.post("/api/refresh")
def refresh(symbol: Optional[str] = Query(None), range_: str = Query("5d", alias="range")):
    symbols = [symbol] if symbol else None
    fetch_realtime.run(symbols=symbols, range_=range_)
    return {"status": "refreshed", "symbol": symbol or "ALL"}


# -- strategies & scanner ---------------------------------------------------
def _strategy_summary(s: dict) -> dict:
    return {
        "id": s.get("id"),
        "name": s.get("name"),
        "category": s.get("category"),
        "weight": s.get("weight", 1),
        "demo": bool(s.get("demo", False)),
    }


@app.get("/api/strategies")
def strategies_list(demo: bool = Query(True, description="include demo strategies")):
    """List published strategies (metadata only) for the Strategies sidebar."""
    return [_strategy_summary(s) for s in strategy_engine.load_strategies(include_demo=demo)]


@app.get("/api/strategies/{strategy_id}")
def strategy_detail(strategy_id: str):
    s = strategy_engine.get_strategy(strategy_id)
    if not s:
        raise HTTPException(404, f"Unknown strategy: {strategy_id}")
    return s


@app.get("/api/scan")
def scan(
    index: Optional[str] = Query(None, description="e.g. NIFTY_50"),
    demo: bool = Query(True, description="include demo strategies"),
):
    """Run every published strategy against every stock (optionally one index).

    Returns the strategy list (with weights) and one row per stock containing the
    per-strategy pass/fail map and the weighted % score.
    """
    strategies = strategy_engine.load_strategies(include_demo=demo)
    stocks = db.list_stocks(index=index)
    funda = db.get_fundamentals_map()
    banned = fno_ban.load_ban_set()
    rows = []
    for st in stocks:
        bars = db.get_recent_bars(st["id"])
        if not bars:
            continue
        full = {s["id"]: strategy_engine.evaluate_full(s, bars) for s in strategies}
        results = {sid: f["state"] for sid, f in full.items()}
        values = {sid: f["value"] for sid, f in full.items()}
        sc = strategy_engine.score(results, strategies)
        f = funda.get(st["id"])
        rows.append({
            "symbol": st["symbol"],
            "company_name": st["company_name"],
            "indices": st["indices"],
            "last_date": bars[-1]["date"],
            "last_close": bars[-1]["close"],
            "results": results,
            "values": values,
            "fundamental": f["score"] if f else None,
            "fno_ban": st["symbol"].upper() in banned,
            **sc,
        })
    rows.sort(key=lambda r: (r["score"] is None, -(r["score"] or 0)))
    return {
        "strategies": [_strategy_summary(s) for s in strategies],
        "count": len(rows),
        "rows": rows,
    }
