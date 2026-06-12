"""Market-wide activity data for the Market Activity page.

- FII/DII: official NSE daily provisional cash-market buy/sell/net (market-wide,
  not per stock).
Cached in the `meta` table; fetched live with a cache fallback.
"""
from __future__ import annotations

import json
import time
from typing import Optional, Dict

from curl_cffi import requests

from config import HTTP_HEADERS, REQUEST_TIMEOUT
import db

FIIDII_URL = "https://www.nseindia.com/api/fiidiiTradeReact"


def fetch_fii_dii() -> Dict:
    s = requests.Session(impersonate="chrome")
    s.headers.update({**HTTP_HEADERS, "Referer": "https://www.nseindia.com/", "Accept": "application/json"})
    try:
        s.get("https://www.nseindia.com", timeout=REQUEST_TIMEOUT)
    except Exception:
        pass
    data = s.get(FIIDII_URL, timeout=REQUEST_TIMEOUT).json()
    out: Dict = {"date": None, "fii": None, "dii": None}
    for row in data:
        cat = (row.get("category") or "").upper()
        rec = {"buy": float(row["buyValue"]), "sell": float(row["sellValue"]), "net": float(row["netValue"])}
        out["date"] = row.get("date")
        if cat.startswith("FII") or cat.startswith("FPI"):
            out["fii"] = rec
        elif cat.startswith("DII"):
            out["dii"] = rec
    return out


def refresh_fii_dii() -> Optional[Dict]:
    try:
        d = fetch_fii_dii()
        d["fetched"] = time.strftime("%Y-%m-%d %H:%M")
        db.set_meta("fii_dii", json.dumps(d))
        return d
    except Exception as e:  # noqa: BLE001
        print(f"FII/DII fetch failed: {e}")
        return load_fii_dii()


def load_fii_dii() -> Optional[Dict]:
    raw = db.get_meta("fii_dii")
    return json.loads(raw) if raw else None


if __name__ == "__main__":
    db.init_db()
    print(refresh_fii_dii())
