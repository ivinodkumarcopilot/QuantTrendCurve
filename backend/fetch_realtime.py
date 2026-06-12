"""Incremental realtime refresh.

Run this frequently (e.g. on app start, on a timer, or via a scheduler) to keep
the database current with Yahoo Finance's (≈15-min delayed) data. It fetches a
short recent window per stock and upserts it, so only the latest bars change.

Because prices_daily uses ON CONFLICT upserts keyed on (stock_id, date), today's
partial bar is updated in place as the session progresses, and yesterday's bar
is corrected to its final settled value.

Usage
-----
    python fetch_realtime.py                 # refresh every stock (range 5d)
    python fetch_realtime.py --symbols RELIANCE TCS
    python fetch_realtime.py --range 1mo     # wider catch-up window
"""
from __future__ import annotations

import argparse
import time

from config import REQUEST_PAUSE
import db
from yahoo import YahooError, fetch_history


def run(symbols: list[str] | None = None, range_: str = "5d") -> None:
    db.init_db()
    targets = db.list_stocks()
    if symbols:
        want = {s.upper() for s in symbols}
        targets = [t for t in targets if t["symbol"].upper() in want]

    total = len(targets)
    ok = failed = 0
    for i, stock in enumerate(targets, 1):
        sym, ticker, sid = stock["symbol"], stock["yahoo_ticker"], stock["id"]
        try:
            bars = fetch_history(ticker, range_=range_, interval="1d")
            db.upsert_prices(sid, bars)
            ok += 1
            last = bars[-1] if bars else None
            tail = f"{last['date']} close={last['close']}" if last else "no data"
            print(f"[{i}/{total}] {sym:<14} refreshed -> {tail}")
        except YahooError as exc:
            failed += 1
            print(f"[{i}/{total}] {sym:<14} FAILED: {exc}")
        time.sleep(REQUEST_PAUSE)

    db.set_meta("last_realtime_refresh", time.strftime("%Y-%m-%d %H:%M:%S"))
    # also refresh the F&O ban list (daily-changing)
    try:
        import fno_ban
        banned = fno_ban.refresh_ban_list()
        print(f"F&O ban list refreshed: {len(banned)} stocks banned.")
    except Exception as e:  # noqa: BLE001
        print(f"F&O ban refresh skipped: {e}")
    try:
        import market
        market.refresh_fii_dii()
        print("FII/DII figures refreshed.")
    except Exception as e:  # noqa: BLE001
        print(f"FII/DII refresh skipped: {e}")
    print(f"\nRefresh complete. updated={ok} failed={failed} (of {total}).")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Incremental realtime refresh")
    ap.add_argument("--symbols", nargs="*", default=None)
    ap.add_argument("--range", dest="range_", default="5d")
    args = ap.parse_args()
    run(symbols=args.symbols, range_=args.range_)
