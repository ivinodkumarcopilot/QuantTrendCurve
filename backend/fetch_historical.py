"""One-time lifetime backfill of daily price data for the whole universe.

Run this ONCE (or whenever you add new constituents). It:
  1. Builds/refreshes the stock universe from NSE index files.
  2. Initialises the SQLite database.
  3. For each stock, downloads the full available history (range='max') from
     Yahoo Finance and upserts it into prices_daily.

The job is idempotent and resumable: by default it skips stocks that already
have data. Use --force to re-download everything. Progress is printed per stock
so a long run is easy to monitor.

Usage
-----
    python fetch_historical.py                 # full universe, skip existing
    python fetch_historical.py --limit 5       # first 5 stocks (for testing)
    python fetch_historical.py --symbols RELIANCE TCS
    python fetch_historical.py --force         # re-download everything
"""
from __future__ import annotations

import argparse
import time

from config import REQUEST_PAUSE
import db
import universe as universe_mod
from yahoo import YahooError, fetch_lifetime


def run(limit: int | None = None, symbols: list[str] | None = None, force: bool = False) -> None:
    print("Building universe from NSE index files ...")
    uni = universe_mod.build_universe()
    universe_mod.save_universe(uni)
    db.init_db()
    db.upsert_stocks(uni)
    print(f"Universe ready: {len(uni)} stocks.\n")

    targets = db.list_stocks()
    if symbols:
        want = {s.upper() for s in symbols}
        targets = [t for t in targets if t["symbol"].upper() in want]
    if limit:
        targets = targets[:limit]

    total = len(targets)
    ok = skipped = failed = 0
    t0 = time.time()

    for i, stock in enumerate(targets, 1):
        sym, ticker, sid = stock["symbol"], stock["yahoo_ticker"], stock["id"]
        if not force and db.latest_price_date(sid):
            skipped += 1
            print(f"[{i}/{total}] {sym:<14} skip (already has data)")
            continue
        try:
            bars = fetch_lifetime(ticker, interval="1d")  # period1=0 -> native daily
            written = db.upsert_prices(sid, bars)
            ok += 1
            first = bars[0]["date"] if bars else "-"
            last = bars[-1]["date"] if bars else "-"
            print(f"[{i}/{total}] {sym:<14} {written:>6} bars  {first} -> {last}")
        except YahooError as exc:
            failed += 1
            print(f"[{i}/{total}] {sym:<14} FAILED: {exc}")
        time.sleep(REQUEST_PAUSE)

    db.set_meta("last_backfill", time.strftime("%Y-%m-%d %H:%M:%S"))
    dt = time.time() - t0
    print(
        f"\nDone in {dt:.0f}s. fetched={ok} skipped={skipped} failed={failed} "
        f"(of {total})."
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Lifetime historical backfill")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--symbols", nargs="*", default=None)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    run(limit=args.limit, symbols=args.symbols, force=args.force)
