"""Yahoo Finance client built on the public chart API.

Yahoo bot-blocks requests by **TLS fingerprint**: plain `requests` is flagged and
rejected with HTTP 429 regardless of rate. We defeat this with `curl_cffi`, which
impersonates a real Chrome TLS handshake (the same approach `yfinance` adopted).

On top of that we do the standard cookie + crumb dance:

  1. Prime a session with Yahoo cookies (GET finance.yahoo.com).
  2. Fetch a "crumb" token, which the data endpoints expect alongside the cookie.
  3. Call the chart endpoint through that same session, passing the crumb.

The session + crumb are created once and reused. On a 429/401 we re-prime once
and retry, with exponential backoff that respects any Retry-After header.

    GET https://query2.finance.yahoo.com/v8/finance/chart/RELIANCE.NS
        ?range=max&interval=1d&crumb=<crumb>

The same endpoint serves the lifetime backfill (range=max) and the realtime
refresh (range=5d). Yahoo data is ≈15 min delayed for NSE, per spec.
"""
from __future__ import annotations

import datetime as dt
import time
from typing import Dict, List, Optional

from curl_cffi import requests

from config import HTTP_HEADERS, MAX_RETRIES, REQUEST_TIMEOUT, YAHOO_CHART_URL

# Browser profile curl_cffi impersonates for the TLS handshake.
IMPERSONATE = "chrome"

CRUMB_URL = "https://query2.finance.yahoo.com/v1/test/getcrumb"
PRIME_URLS = ["https://fc.yahoo.com", "https://finance.yahoo.com"]


class YahooError(RuntimeError):
    pass


# -- session / crumb management --------------------------------------------
_session: Optional[requests.Session] = None
_crumb: Optional[str] = None


def _new_session() -> "requests.Session":
    s = requests.Session(impersonate=IMPERSONATE)
    s.headers.update(HTTP_HEADERS)
    for url in PRIME_URLS:
        try:
            s.get(url, timeout=REQUEST_TIMEOUT)
        except Exception:  # noqa: BLE001 — fc.yahoo.com 404s but still sets a cookie
            pass
    return s


def _fetch_crumb(s: requests.Session) -> str:
    r = s.get(CRUMB_URL, timeout=REQUEST_TIMEOUT)
    if r.status_code != 200 or not r.text or "Too Many Requests" in r.text:
        raise YahooError(f"crumb fetch failed (HTTP {r.status_code}): {r.text[:60]!r}")
    return r.text.strip()


def _ensure_session(force: bool = False) -> None:
    global _session, _crumb
    if force or _session is None or _crumb is None:
        _session = _new_session()
        _crumb = _fetch_crumb(_session)


def _request_chart(ticker: str, params: Dict) -> Dict:
    url = YAHOO_CHART_URL.format(symbol=ticker)
    last_err = ""
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            _ensure_session(force=attempt > 1)  # re-prime on retries
            q = dict(params)
            q["crumb"] = _crumb
            resp = _session.get(url, params=q, headers=HTTP_HEADERS, timeout=REQUEST_TIMEOUT)
            if resp.status_code in (401, 429):
                retry_after = resp.headers.get("Retry-After")
                wait = float(retry_after) if retry_after else 2.0 * attempt
                last_err = f"HTTP {resp.status_code} (rate limited)"
                time.sleep(min(wait, 10))
                continue
            resp.raise_for_status()
            return resp.json()
        except YahooError as exc:
            last_err = str(exc)
            time.sleep(1.5 * attempt)
        except Exception as exc:  # noqa: BLE001 — curl_cffi transport/timeouts
            last_err = repr(exc)
            time.sleep(1.5 * attempt)
    raise YahooError(f"Failed to fetch {ticker}: {last_err}")


# -- parsing ----------------------------------------------------------------
def _parse_chart(payload: Dict) -> List[Dict]:
    chart = payload.get("chart", {})
    if chart.get("error"):
        raise YahooError(str(chart["error"]))
    results = chart.get("result")
    if not results:
        return []
    res = results[0]
    timestamps = res.get("timestamp") or []
    indicators = res.get("indicators", {})
    quote = (indicators.get("quote") or [{}])[0]
    adj = indicators.get("adjclose") or []
    adjclose = adj[0].get("adjclose") if adj else None

    opens = quote.get("open") or []
    highs = quote.get("high") or []
    lows = quote.get("low") or []
    closes = quote.get("close") or []
    volumes = quote.get("volume") or []

    bars: List[Dict] = []
    for i, ts in enumerate(timestamps):
        close = closes[i] if i < len(closes) else None
        if close is None:  # skip incomplete/holiday rows
            continue
        date = dt.datetime.utcfromtimestamp(ts).strftime("%Y-%m-%d")
        bars.append(
            {
                "date": date,
                "open": opens[i] if i < len(opens) else None,
                "high": highs[i] if i < len(highs) else None,
                "low": lows[i] if i < len(lows) else None,
                "close": close,
                "adj_close": adjclose[i] if adjclose and i < len(adjclose) else close,
                "volume": volumes[i] if i < len(volumes) else None,
            }
        )
    return bars


# -- public API -------------------------------------------------------------
def fetch_history(
    ticker: str,
    range_: str = "max",
    interval: str = "1d",
    period1: Optional[int] = None,
    period2: Optional[int] = None,
) -> List[Dict]:
    """Fetch OHLCV bars.

    IMPORTANT: Yahoo auto-coarsens the interval when you pass range='max' (you get
    monthly bars over a 20-year span, not daily). For TRUE daily lifetime data,
    pass explicit epoch bounds instead — period1=0, period2=now — which preserves
    full daily resolution regardless of span. fetch_lifetime() does exactly that.

    For short refresh windows, range_='5d' is fine and returns daily bars.
    """
    params: Dict = {"interval": interval, "events": "div,splits", "includeAdjustedClose": "true"}
    if period1 is not None and period2 is not None:
        params["period1"] = int(period1)
        params["period2"] = int(period2)
    else:
        params["range"] = range_
    return _parse_chart(_request_chart(ticker, params))


def fetch_lifetime(ticker: str, interval: str = "1d") -> List[Dict]:
    """Fetch full daily history at native resolution (period1=0 -> now)."""
    return fetch_history(ticker, interval=interval, period1=0, period2=int(time.time()))


def fetch_quote(ticker: str) -> Optional[Dict]:
    """Fetch the most recent (delayed) price point for a ticker."""
    payload = _request_chart(ticker, {"range": "1d", "interval": "1m"})
    results = payload.get("chart", {}).get("result")
    if not results:
        return None
    meta = results[0].get("meta", {})
    return {
        "ticker": ticker,
        "price": meta.get("regularMarketPrice"),
        "previous_close": meta.get("chartPreviousClose"),
        "currency": meta.get("currency"),
        "exchange": meta.get("exchangeName"),
        "market_time": meta.get("regularMarketTime"),
    }


if __name__ == "__main__":
    bars = fetch_history("RELIANCE.NS", range_="1mo")
    print(f"RELIANCE.NS: {len(bars)} bars; latest: {bars[-1] if bars else 'none'}")
    print("quote:", fetch_quote("RELIANCE.NS"))
