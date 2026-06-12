"""Fetch fundamentals for the universe and store a SECTOR-RELATIVE 0-100 score.

Two passes:
  1. Fetch raw metrics (ROE, P/E, D/E, margins, growth, current ratio) per stock.
  2. Score each metric as a percentile vs the stock's INDUSTRY peers, then blend
     with the standard weights. Industries with too few peers fall back to the
     whole-universe ranking.

Run periodically (weekly is plenty — see run_fundamentals.sh + cron):

    python fetch_fundamentals.py
    python fetch_fundamentals.py --absolute    # use absolute thresholds instead
"""
from __future__ import annotations

import argparse
import json
import time

from config import REQUEST_PAUSE
import db
import fundamentals as fnd


def run(symbols=None, absolute=False) -> None:
    db.init_db()
    targets = db.list_stocks()
    if symbols:
        want = {s.upper() for s in symbols}
        targets = [t for t in targets if t["symbol"].upper() in want]

    # ---- pass 1: fetch raw metrics ----
    metrics_by_id, industry_by_id, sym_by_id = {}, {}, {}
    total = len(targets); got = 0
    for i, st in enumerate(targets, 1):
        m = fnd.fetch_metrics(st["yahoo_ticker"])
        metrics_by_id[st["id"]] = m
        industry_by_id[st["id"]] = st.get("industry")
        sym_by_id[st["id"]] = st["symbol"]
        got += 1 if m else 0
        print(f"[{i}/{total}] {st['symbol']:<14} {'ok' if m else 'no data'}")
        time.sleep(REQUEST_PAUSE)

    # ---- pass 2: score ----
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    if absolute:
        scored = {sid: fnd.score_from_metrics(m) for sid, m in metrics_by_id.items()}
    else:
        scored = fnd.compute_sector_relative(metrics_by_id, industry_by_id)

    saved = 0
    for sid, sc in scored.items():
        if not sc:
            continue
        payload = {"components": sc["components"], "metrics": sc.get("metrics"),
                   "industry": sc.get("industry"), "peers": sc.get("peers"),
                   "mode": "absolute" if absolute else "sector"}
        db.upsert_fundamental(sid, sc["score"], sc["coverage"], json.dumps(payload), now)
        saved += 1
    db.set_meta("last_fundamentals", now)
    print(f"\nDone. fetched={got}/{total}  scored={saved}  mode={'absolute' if absolute else 'sector-relative'}.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", nargs="*", default=None)
    ap.add_argument("--absolute", action="store_true", help="use absolute thresholds, not sector-relative")
    args = ap.parse_args()
    run(symbols=args.symbols, absolute=args.absolute)
