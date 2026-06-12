"""Build the stock universe from official NSE / NIFTY index constituent files.

Nifty 200 is a superset of Nifty 50 and Nifty Next 50, so the universe is the
union of all three lists (~200 unique stocks). Each stock is tagged with the
indices it belongs to, so the frontend can filter by index.
"""
from __future__ import annotations

import csv
import io
import json
import time
from typing import Dict, List

import requests

from config import (
    HTTP_HEADERS,
    NIFTY_INDEX_FILES,
    REQUEST_TIMEOUT,
    UNIVERSE_CACHE,
    YAHOO_SUFFIX,
)


def _download_csv(url: str) -> List[Dict[str, str]]:
    """Download one NSE constituent CSV and return a list of row dicts."""
    resp = requests.get(url, headers=HTTP_HEADERS, timeout=REQUEST_TIMEOUT)
    resp.raise_for_status()
    reader = csv.DictReader(io.StringIO(resp.text))
    # Normalise header whitespace.
    rows = []
    for row in reader:
        rows.append({(k or "").strip(): (v or "").strip() for k, v in row.items()})
    return rows


def build_universe() -> List[Dict]:
    """Download all index files and merge into a master universe list.

    Returns a list of dicts:
        {
          "symbol": "RELIANCE",
          "yahoo_ticker": "RELIANCE.NS",
          "company_name": "Reliance Industries Ltd.",
          "industry": "Oil Gas & Consumable Fuels",
          "isin": "INE002A01018",
          "indices": ["NIFTY_50", "NIFTY_200"]
        }
    """
    by_symbol: Dict[str, Dict] = {}

    for index_name, url in NIFTY_INDEX_FILES.items():
        rows = _download_csv(url)
        for row in rows:
            symbol = row.get("Symbol", "").strip()
            if not symbol:
                continue
            entry = by_symbol.setdefault(
                symbol,
                {
                    "symbol": symbol,
                    "yahoo_ticker": f"{symbol}{YAHOO_SUFFIX}",
                    "company_name": row.get("Company Name", "").strip(),
                    "industry": row.get("Industry", "").strip(),
                    "isin": row.get("ISIN Code", "").strip(),
                    "indices": [],
                },
            )
            if index_name not in entry["indices"]:
                entry["indices"].append(index_name)

    universe = sorted(by_symbol.values(), key=lambda x: x["company_name"] or x["symbol"])
    return universe


def save_universe(universe: List[Dict]) -> None:
    payload = {"generated_at": int(time.time()), "count": len(universe), "stocks": universe}
    UNIVERSE_CACHE.write_text(json.dumps(payload, indent=2, ensure_ascii=False))


def load_universe() -> List[Dict]:
    if UNIVERSE_CACHE.exists():
        return json.loads(UNIVERSE_CACHE.read_text())["stocks"]
    return []


if __name__ == "__main__":
    uni = build_universe()
    save_universe(uni)
    n50 = sum(1 for s in uni if "NIFTY_50" in s["indices"])
    nn50 = sum(1 for s in uni if "NIFTY_NEXT_50" in s["indices"])
    n200 = sum(1 for s in uni if "NIFTY_200" in s["indices"])
    print(f"Universe built: {len(uni)} unique stocks")
    print(f"  NIFTY 50      : {n50}")
    print(f"  NIFTY NEXT 50 : {nn50}")
    print(f"  NIFTY 200     : {n200}")
    print(f"Saved to {UNIVERSE_CACHE}")
