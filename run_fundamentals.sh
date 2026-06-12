#!/usr/bin/env bash
# Weekly fundamentals refresh for QuantTrendCurve.
# Fetches Yahoo fundamentals for the universe and stores the sector-relative
# 0-100 score in the SQLite DB. Safe to run on a schedule (see crontab below).
set -e
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/backend"
[ -d .venv ] && source .venv/bin/activate
echo "[$(date)] QTC fundamentals refresh starting"
python fetch_fundamentals.py >> "$ROOT/data/fundamentals.log" 2>&1
echo "[$(date)] done (log: data/fundamentals.log)"
