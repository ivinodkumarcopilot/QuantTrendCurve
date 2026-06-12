"""NSE F&O 'securities in ban period' list.

A stock's F&O enters a ban when aggregate open interest crosses 95% of its
Market-Wide Position Limit (MWPL); only position-reducing trades are allowed
until OI falls back below 80%. NSE publishes the list daily as a small CSV.

We fetch it, parse the banned symbols, and cache them in the `meta` table so the
scanner can flag those stocks (their name is shown in red).
"""
from __future__ import annotations

import json
import time
from typing import Set

from curl_cffi import requests

from config import HTTP_HEADERS, REQUEST_TIMEOUT
import db

BAN_URL = "https://nsearchives.nseindia.com/content/fo/fo_secban.csv"


def fetch_ban_set() -> Set[str]:
    """Return the set of NSE symbols currently in the F&O ban period."""
    s = requests.Session(impersonate="chrome")
    s.headers.update({**HTTP_HEADERS, "Referer": "https://www.nseindia.com/"})
    text = s.get(BAN_URL, timeout=REQUEST_TIMEOUT).text
    out: Set[str] = set()
    for ln in text.splitlines():
        ln = ln.strip()
        if not ln or ln.lower().startswith("securities in ban"):
            continue
        # rows look like "1,IDEA"  (index, symbol)
        parts = [p.strip() for p in ln.split(",")]
        sym = parts[1] if len(parts) >= 2 else parts[0]
        if sym and sym.upper() != "NIL":
            out.add(sym.upper())
    return out


def refresh_ban_list() -> Set[str]:
    """Fetch + store the ban set in meta. Returns the set."""
    try:
        banned = fetch_ban_set()
    except Exception as e:  # noqa: BLE001
        print(f"F&O ban fetch failed: {e}")
        return load_ban_set()
    db.set_meta("fno_ban", json.dumps({"date": time.strftime("%Y-%m-%d"),
                                       "symbols": sorted(banned)}))
    return banned


def load_ban_set() -> Set[str]:
    """Read the cached ban set from meta."""
    raw = db.get_meta("fno_ban")
    if not raw:
        return set()
    try:
        return set(json.loads(raw).get("symbols", []))
    except Exception:  # noqa: BLE001
        return set()


if __name__ == "__main__":
    db.init_db()
    b = refresh_ban_list()
    print(f"F&O ban list ({len(b)}): {sorted(b)}")
