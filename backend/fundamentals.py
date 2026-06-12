"""Fundamental data fetch + 0-100 scoring.

Fundamentals are slow-changing, so they're fetched periodically (not every scan)
and stored in the `fundamentals` table. The score is a transparent weighted blend
of seven common metrics; missing metrics are dropped and the remaining weights are
re-normalised so a stock isn't penalised for a gap in Yahoo's data.

NOTE: thresholds are absolute (cross-sector). P/E and debt/equity in particular
vary a lot by industry (banks carry high leverage by nature), so treat the score
as a rough screen, not a verdict. A sector-relative version can come later.
"""
from __future__ import annotations

import time
from typing import Dict, Optional

from curl_cffi import requests

from config import HTTP_HEADERS, REQUEST_TIMEOUT

QS_URL = "https://query2.finance.yahoo.com/v10/finance/quoteSummary/{ticker}"
MODULES = "financialData,defaultKeyStatistics,summaryDetail"

# component weights (sum 100)
WEIGHTS = {
    "roe": 22, "pe": 20, "de": 15, "margin": 13,
    "rev_growth": 12, "earn_growth": 10, "current_ratio": 8,
}

_session = None
_crumb = None


def _ensure_session(force=False):
    global _session, _crumb
    if force or _session is None or _crumb is None or "{" in (_crumb or "{"):
        s = requests.Session(impersonate="chrome")
        s.headers.update(HTTP_HEADERS)
        # Prime fc.yahoo.com FIRST (sets the consent cookie) then finance.yahoo.com,
        # otherwise the crumb comes back invalid and quoteSummary returns 401.
        for u in ("https://fc.yahoo.com", "https://finance.yahoo.com"):
            try:
                s.get(u, timeout=REQUEST_TIMEOUT)
            except Exception:
                pass
        crumb = s.get("https://query2.finance.yahoo.com/v1/test/getcrumb",
                      timeout=REQUEST_TIMEOUT).text.strip()
        if "{" in crumb or not crumb:        # invalid crumb blob -> treat as failure
            raise RuntimeError("could not obtain a valid Yahoo crumb")
        _session, _crumb = s, crumb


def fetch_metrics(ticker: str) -> Optional[Dict]:
    """Fetch raw fundamental metrics for a Yahoo ticker."""
    for attempt in range(1, 4):
        try:
            _ensure_session(force=attempt > 1)
            r = _session.get(QS_URL.format(ticker=ticker),
                             params={"modules": MODULES, "crumb": _crumb},
                             timeout=REQUEST_TIMEOUT)
            if r.status_code in (401, 429):
                time.sleep(1.5 * attempt); continue
            r.raise_for_status()
            res = r.json()["quoteSummary"]["result"]
            if not res:
                return None
            d = res[0]
            fd, ks, sd = d.get("financialData", {}), d.get("defaultKeyStatistics", {}), d.get("summaryDetail", {})
            g = lambda x: x.get("raw") if isinstance(x, dict) else None
            return {
                "roe": g(fd.get("returnOnEquity")),
                "margin": g(fd.get("profitMargins")),
                "rev_growth": g(fd.get("revenueGrowth")),
                "earn_growth": g(fd.get("earningsGrowth")),
                "de": g(fd.get("debtToEquity")),
                "current_ratio": g(fd.get("currentRatio")),
                "pe": g(sd.get("trailingPE")),
                "pb": g(ks.get("priceToBook")),
                "recommendation": fd.get("recommendationKey"),
            }
        except Exception:
            time.sleep(1.0 * attempt)
    return None


def _clamp(x, lo=0.0, hi=100.0):
    return max(lo, min(hi, x))


def _component_scores(m: Dict) -> Dict[str, float]:
    """Map each raw metric to 0-100 (None if missing)."""
    s: Dict[str, Optional[float]] = {}
    roe = m.get("roe");           s["roe"] = None if roe is None else _clamp(roe / 0.25 * 100)
    mar = m.get("margin");        s["margin"] = None if mar is None else _clamp(mar / 0.20 * 100)
    rg = m.get("rev_growth");     s["rev_growth"] = None if rg is None else _clamp(50 + rg / 0.20 * 50)
    eg = m.get("earn_growth");    s["earn_growth"] = None if eg is None else _clamp(50 + eg / 0.20 * 50)
    pe = m.get("pe")
    s["pe"] = None if pe is None else (10.0 if pe <= 0 else _clamp(100 - (pe - 10) / 40 * 100))
    de = m.get("de");             s["de"] = None if de is None else _clamp(100 - de / 2.0)
    cr = m.get("current_ratio");  s["current_ratio"] = None if cr is None else _clamp((cr - 0.5) / 1.5 * 100)
    return s


def score_from_metrics(m: Optional[Dict]) -> Optional[Dict]:
    """Weighted 0-100 fundamental score with the per-component breakdown."""
    if not m:
        return None
    comp = _component_scores(m)
    num = den = 0.0
    for k, w in WEIGHTS.items():
        if comp.get(k) is not None:
            num += comp[k] * w
            den += w
    if den == 0:
        return None
    return {
        "score": round(num / den, 1),
        "components": {k: (round(v, 0) if v is not None else None) for k, v in comp.items()},
        "metrics": m,
        "coverage": round(den / sum(WEIGHTS.values()) * 100),
    }


# -- sector-relative scoring ------------------------------------------------
# direction: +1 = higher is better, -1 = lower is better
METRIC_DIR = {"roe": 1, "margin": 1, "rev_growth": 1, "earn_growth": 1,
              "current_ratio": 1, "pe": -1, "de": -1}


def _pct_rank(peer_vals, x, higher_better) -> Optional[float]:
    """Percentile of x within its peers (0-100)."""
    n = len(peer_vals)
    if n == 0:
        return None
    if n == 1:
        return 50.0
    if higher_better:
        c = sum(1 for v in peer_vals if v <= x)
    else:
        c = sum(1 for v in peer_vals if v >= x)
    return round(c / n * 100.0, 0)


def compute_sector_relative(metrics_by_id: Dict[int, Optional[Dict]],
                            industry_by_id: Dict[int, str], min_peers: int = 4) -> Dict[int, Optional[Dict]]:
    """Score each stock's metrics as a percentile vs its industry peers.

    If an industry has fewer than `min_peers` stocks with a given metric, that
    metric falls back to ranking against the whole universe. Loss-making P/E
    (<= 0) is treated as worst. Returns id -> {score, components, metrics, ...}.
    """
    groups: Dict[str, list] = {}
    for sid, ind_ in industry_by_id.items():
        groups.setdefault(ind_ or "NA", []).append(sid)
    all_ids = list(metrics_by_id.keys())

    def peer_values(ids, k):
        vals = []
        for p in ids:
            mp = metrics_by_id.get(p)
            if mp and mp.get(k) is not None:
                v = mp[k]
                if k == "pe" and v <= 0:    # loss-making ranks worst for a "lower is better" metric
                    v = float("inf")
                vals.append(v)
        return vals

    out: Dict[int, Optional[Dict]] = {}
    for sid, m in metrics_by_id.items():
        if not m:
            out[sid] = None
            continue
        ind_ = industry_by_id.get(sid) or "NA"
        peers = groups.get(ind_, [])
        comp: Dict[str, Optional[float]] = {}
        num = den = 0.0
        for k, w in WEIGHTS.items():
            x = m.get(k)
            if x is None:
                comp[k] = None
                continue
            xx = float("inf") if (k == "pe" and x <= 0) else x
            pv = peer_values(peers, k)
            if len(pv) < min_peers:
                pv = peer_values(all_ids, k)
            sc = _pct_rank(pv, xx, METRIC_DIR[k] > 0)
            comp[k] = sc
            if sc is not None:
                num += sc * w; den += w
        out[sid] = {
            "score": round(num / den, 1) if den else None,
            "components": comp, "metrics": m,
            "coverage": round(den / sum(WEIGHTS.values()) * 100),
            "industry": ind_, "peers": len(peers),
        }
    return out


if __name__ == "__main__":
    for t in ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS"]:
        sc = score_from_metrics(fetch_metrics(t))
        print(t, "->", sc["score"] if sc else None, "(coverage", f"{sc['coverage']}%)" if sc else "n/a")
        time.sleep(0.8)
