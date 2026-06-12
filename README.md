# QuantTrendCurve — Backend

Backend for a stock price-data application covering **Nifty 50**, **Nifty Next 50**,
and **Nifty 200**. It does a one-time *lifetime* historical backfill from Yahoo
Finance into a local SQLite database, then keeps that database current with
incremental (≈15-min delayed) refreshes. A FastAPI service exposes the data for
the desktop/web frontend.

> Nifty 200 is a superset of Nifty 50 + Nifty Next 50, so the universe is the
> **union (~204 unique stocks)**, with each stock tagged by the indices it belongs
> to. No stock is downloaded twice.

## Layout

```
QuantTrendCurve/
├── backend/
│   ├── config.py            # paths, URLs, rate-limit settings
│   ├── universe.py          # builds the stock list from official NSE index CSVs
│   ├── db.py                # SQLite schema + data-access helpers
│   ├── yahoo.py             # Yahoo Finance chart-API client (requests-based)
│   ├── fetch_historical.py  # ONE-TIME lifetime backfill
│   ├── fetch_realtime.py    # incremental delayed refresh
│   ├── main.py              # FastAPI app (the frontend's API)
│   └── requirements.txt
└── data/
    ├── universe.json        # cached universe (204 stocks) — already generated
    └── quanttrend.db        # SQLite DB (created when you run the backfill)
```

## Setup (on your Mac)

```bash
cd QuantTrendCurve/backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

## Step 1 — One-time lifetime backfill

Downloads the full available daily history for every stock and stores it in
`data/quanttrend.db`. Run this **once**. It is idempotent and resumable: re-running
skips stocks that already have data (use `--force` to re-download).

```bash
python fetch_historical.py                 # full universe (~204 stocks, a few minutes)
python fetch_historical.py --limit 5        # quick test on the first 5
python fetch_historical.py --symbols RELIANCE TCS INFY
```

Each stock prints its bar count and date range as it completes.

## Step 2 — Keep it current (delayed realtime)

Fetches a short recent window per stock and upserts it, so today's bar updates in
place and yesterday's settles to its final value.

```bash
python fetch_realtime.py            # refresh every stock (last 5 days)
python fetch_realtime.py --range 1mo   # wider catch-up after a gap
```

Run it on app start and/or on a timer. (For minute-level intraday you can later
add `interval="5m"` over a short range.)

## Step 3 — Start the API

```bash
uvicorn main:app --reload --port 8000
# Interactive docs: http://localhost:8000/docs
```

### Endpoints (the frontend contract)

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/health` | service + data status (stock count, last refresh) |
| GET | `/api/indices` | index filters + counts for the sidebar |
| GET | `/api/stocks?index=&search=` | stock list; supports the sidebar search box |
| GET | `/api/stocks/{symbol}` | single stock metadata |
| GET | `/api/stocks/{symbol}/prices?start=&end=` | OHLCV history for the chart |
| GET | `/api/stocks/{symbol}/quote` | latest delayed quote |
| POST | `/api/refresh?symbol=` | trigger a realtime refresh |
| GET | `/api/strategies` | list published strategies (name, category, weight) |
| GET | `/api/strategies/{id}` | full strategy doc + rule definition |
| GET | `/api/scan?index=` | run every strategy across the universe → pass/fail matrix + weighted score + fundamental score |
| GET | `/api/stocks/{symbol}/fundamentals` | fundamental score + per-metric breakdown |

Example:

```bash
curl "http://localhost:8000/api/stocks?index=NIFTY_50&search=rel"
curl "http://localhost:8000/api/stocks/RELIANCE/prices?start=2024-01-01"
```

## Notes & design choices

- **Data source:** Yahoo Finance chart API. NSE symbols use the `.NS` suffix
  (e.g. `RELIANCE.NS`). Data is delayed ~15 minutes — acceptable per spec.
- **Storage:** single SQLite file (`data/quanttrend.db`). `prices_daily` is keyed
  on `(stock_id, date)` so every fetch is an idempotent upsert.
- **Bot blocking (HTTP 429):** Yahoo rejects plain `requests` based on its TLS
  fingerprint. The client uses **`curl_cffi`** to impersonate a real Chrome
  handshake, plus the Yahoo cookie + crumb flow. This is what makes the fetch
  reliable; without it you get `429 Too Many Requests` on the very first call.
- **True daily history:** `range=max` makes Yahoo down-sample to monthly bars
  over long spans. The backfill instead uses explicit epoch bounds
  (`period1=0 → now`) via `fetch_lifetime()`, preserving native daily resolution
  (e.g. RELIANCE/INFY go back to 1996 with ~7,600 daily bars).
- **Rate limiting:** the backfill paces requests (`REQUEST_PAUSE` in `config.py`)
  and retries with backoff. If you still hit 429, increase `REQUEST_PAUSE`.
- **Universe freshness:** `universe.py` pulls the *live* official constituent lists
  from NSE Indices each time the backfill runs, so index changes are picked up.
- **CORS** is open to all origins so a local Tauri/Electron or browser frontend can
  call the API during development.

## Strategies & the Scanner

The app has three sections (top nav): **Charts**, **Strategies**, **Scanner**.

- **Strategies** are *consumed*, not authored here. Each is a JSON file in
  `backend/strategies/`. Your separate strategy-builder app publishes finalized
  strategies by dropping JSON files into that folder — see
  `backend/strategies/STRATEGY_FORMAT.md` for the exact contract. Ten starter
  strategies ship as working examples.
- The **Scanner** runs every published strategy against every stock and renders a
  matrix: one row per stock, one column per strategy (green = pass, red = fail,
  gray = not enough history), and a final **weighted-score** column
  (`100 × passed-weight ÷ evaluated-weight`). Weights are adjustable live in the UI,
  and any column or the score is sortable.

Indicators (SMA, EMA, RSI, MACD, ROC, highest/lowest) are implemented in pure
Python in `backend/indicators.py` — no extra dependencies. A full 200-stock scan
runs in well under a second against the local SQLite data.

## Fundamental score (sector-relative)

A 0–100 fundamental score per stock, shown as its own column in the Scanner
(green ≥70 / amber 40–69 / red <40). It blends seven metrics (ROE, P/E,
debt/equity, net margin, revenue & earnings growth, current ratio) — each scored
as a **percentile against the stock's industry peers**, so banks are judged
against banks, IT against IT, etc. (industries with too few peers fall back to a
whole-universe ranking). Data is from Yahoo.

Populate / refresh it:

```bash
cd backend && source .venv/bin/activate
python fetch_fundamentals.py            # sector-relative (default)
python fetch_fundamentals.py --absolute # absolute thresholds instead
```

### Weekly auto-refresh

Fundamentals change slowly, so refresh weekly via `run_fundamentals.sh` + cron:

```bash
crontab -e
# add (runs every Sunday 08:00):
0 8 * * 0 /Users/vinodkumar/Documents/Claude/Projects/QuantTrendCurve/run_fundamentals.sh
```

On a laptop that may be asleep at that time, a launchd agent with
`StartCalendarInterval` is more reliable (it runs at next wake) — ask if you want
the plist. Output is logged to `data/fundamentals.log`.

## F&O ban flag

A stock's F&O enters a **ban period** when aggregate open interest crosses **95%
of its Market-Wide Position Limit (MWPL)** (lifts below 80%). NSE publishes the
list daily; we fetch `fo_secban.csv`, cache the banned symbols, and the Scanner
shows those stocks' names in **red with a ⛔**. The list refreshes automatically
during `fetch_realtime.py`, or on demand:

```bash
python -c "import db,fno_ban; db.init_db(); print(fno_ban.refresh_ban_list())"
# or POST /api/fno-ban/refresh
```

## Web app later

The same FastAPI service and SQLite schema power the web version unchanged — only
the frontend host differs (desktop shell vs. browser). For multi-user cloud hosting
you can later point `QTC_DB_PATH` at PostgreSQL with minimal changes to `db.py`.
