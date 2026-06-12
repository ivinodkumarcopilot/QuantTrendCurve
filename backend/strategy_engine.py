"""Strategy definition loader + declarative rule evaluator.

This app does NOT author strategies. It *consumes* finalized strategy definitions
that your separate strategy-builder app publishes into `backend/strategies/` as
JSON files. Each file is one strategy.

------------------------------------------------------------------------------
PUBLISHED STRATEGY JSON FORMAT  (the contract your builder app must emit)
------------------------------------------------------------------------------
{
  "id": "golden_cross",                      # unique, stable id
  "name": "Golden Cross",                    # display name
  "category": "Trend",                       # free-text grouping
  "weight": 1.5,                             # weightage for the score (>= 0)
  "documentation": "Markdown text…",         # shown on the Strategies page
  "rules": { <group> }                       # the pass/fail logic
}

A <group> is:   {"all": [ <node>, … ]}   (every node must pass)
           or:  {"any": [ <node>, … ]}   (at least one node passes)
A <node> is a nested <group> OR a <condition>.

A <condition> is: {"left": <operand>, "op": "<op>", "right": <operand>}
  ops: ">", ">=", "<", "<=", "==", "cross_above", "cross_below"

An <operand> is a constant number, OR:
  {"indicator": "close|open|high|low|volume"}
  {"indicator": "sma|ema|rsi|roc",  "period": N,  ["source": "close"]}
  {"indicator": "macd",  "line": "macd|signal|hist"}
  {"indicator": "highest|lowest", "period": N, ["source": "high|low|close"]}
  {"value": 1350}                            # explicit constant
  any operand may add  "offset": k           # k bars back (0 = latest)

Evaluation happens at the latest bar. `cross_above`/`cross_below` compare the
latest bar against the previous one.
------------------------------------------------------------------------------
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional

import indicators as ind
from config import BACKEND_DIR

STRATEGY_DIR = BACKEND_DIR / "strategies"


# ---- loading --------------------------------------------------------------
def load_strategies(include_demo: bool = True) -> List[Dict]:
    """Load published strategy JSON files, sorted by name.

    `include_demo=False` hides strategies flagged with `"demo": true` — these are
    the built-in sample strategies, shown only when Demo mode is on. Real strategies
    published by the builder app omit the flag (or set it false) and always show.
    """
    if not STRATEGY_DIR.exists():
        return []
    out = []
    for path in sorted(STRATEGY_DIR.glob("*.json")):
        try:
            s = json.loads(path.read_text())
        except json.JSONDecodeError as e:
            raise ValueError(f"Invalid strategy JSON in {path.name}: {e}") from e
        if not include_demo and s.get("demo"):
            continue
        out.append(s)
    out.sort(key=lambda s: s.get("name", s.get("id", "")))
    return out


def get_strategy(strategy_id: str) -> Optional[Dict]:
    for s in load_strategies():
        if s.get("id") == strategy_id:
            return s
    return None


# ---- indicator context ----------------------------------------------------
class Series:
    """Holds OHLCV lists and lazily computes/caches indicator series."""

    def __init__(self, bars: List[Dict]):
        self.close = [b["close"] for b in bars]
        self.open = [b.get("open") for b in bars]
        self.high = [b.get("high") for b in bars]
        self.low = [b.get("low") for b in bars]
        self.volume = [b.get("volume") or 0 for b in bars]
        self._cache: Dict[str, List] = {}

    def _src(self, name: str) -> List[float]:
        return {"close": self.close, "open": self.open,
                "high": self.high, "low": self.low, "volume": self.volume}.get(name, self.close)

    def resolve(self, operand) -> List:
        """Return the full aligned series for an operand."""
        if isinstance(operand, (int, float)):
            return [float(operand)] * len(self.close)
        if "value" in operand:
            return [float(operand["value"])] * len(self.close)

        kind = operand["indicator"]
        period = operand.get("period")
        source = operand.get("source", "close")
        # Cache key = all operand fields that affect the series (everything except
        # offset, which is applied later in at()). Robust for multi-param indicators.
        key = json.dumps({k: v for k, v in operand.items() if k != "offset"}, sort_keys=True)
        if key in self._cache:
            return self._cache[key]

        if kind in ("close", "open", "high", "low", "volume"):
            series = self._src(kind)
        elif kind == "sma":
            series = ind.sma(self._src(source), period)
        elif kind == "ema":
            series = ind.ema(self._src(source), period)
        elif kind == "rsi":
            series = ind.rsi(self._src(source), period or 14)
        elif kind == "roc":
            series = ind.roc(self._src(source), period)
        elif kind == "highest":
            series = ind.highest(self._src(source if source != "close" else "high"), period)
        elif kind == "lowest":
            series = ind.lowest(self._src(source if source != "close" else "low"), period)
        elif kind == "macd":
            m, s, h = ind.macd(self.close)
            series = {"macd": m, "signal": s, "hist": h}.get(operand.get("line", "macd"), m)
        elif kind == "stc":
            series = ind.stc(
                self._src(source),
                fast=operand.get("fast", 23), slow=operand.get("slow", 50),
                cycle=operand.get("cycle", 10), d1=operand.get("d1", 3), d2=operand.get("d2", 3),
            )
        elif kind == "stochrsi":
            k, d = ind.stoch_rsi(
                self._src(source),
                rsi_len=operand.get("rsi_len", 14), stoch_len=operand.get("stoch_len", 14),
                k_smooth=operand.get("k_smooth", 3), d_smooth=operand.get("d_smooth", 3),
            )
            series = d if operand.get("line") == "d" else k
        elif kind == "ema_slope_deg":
            series = ind.ema_slope_deg(self._src(source),
                                       period=operand.get("period", 9),
                                       lookback=operand.get("lookback", 5))
        elif kind == "ema_cross_age":
            series = ind.ema_cross_age(self.close,
                                       fast=operand.get("fast", 9), slow=operand.get("slow", 21),
                                       direction=operand.get("direction", "up"))
        elif kind == "fvg":
            fsig, flvl = ind.fvg(self.high, self.low, self.close,
                                 lookback=operand.get("lookback", 20),
                                 recent_tap=operand.get("recent_tap", 3),
                                 min_gap_pct=operand.get("min_gap_pct", 0.5))
            series = flvl if operand.get("line") == "level" else fsig
        elif kind == "stochrsi_double":
            series = ind.stochrsi_double(
                self.close,
                window=operand.get("window", 20), recent_turn=operand.get("recent_turn", 2),
                depth_tol=operand.get("depth_tol", 12.0), sep=operand.get("sep", 8.0),
                rsi_len=operand.get("rsi_len", 14), stoch_len=operand.get("stoch_len", 14),
                k_smooth=operand.get("k_smooth", 3), d_smooth=operand.get("d_smooth", 3),
            )
        elif kind == "stochrsi_bottom":
            series = ind.stochrsi_bottom(
                self.close,
                window=operand.get("window", 20),
                rsi_len=operand.get("rsi_len", 14), stoch_len=operand.get("stoch_len", 14),
                k_smooth=operand.get("k_smooth", 3), d_smooth=operand.get("d_smooth", 3),
                depth_tol=operand.get("depth_tol", 12.0), sep=operand.get("sep", 8.0),
                recent_turn=operand.get("recent_turn", 7), rise_margin=operand.get("rise_margin", 4.0),
                flat_band=operand.get("flat_band", 10.0),
                oversold=operand.get("oversold", 20.0), mid=operand.get("mid", 50.0),
                overbought=operand.get("overbought", 80.0),
            )
        elif kind == "stc_turn_price":
            series = ind.stc_turn_price(
                self.close,
                fast=operand.get("fast", 23), slow=operand.get("slow", 50),
                cycle=operand.get("cycle", 10), d1=operand.get("d1", 3), d2=operand.get("d2", 3),
            )
        elif kind == "alma":
            series = ind.alma(self._src(source), period,
                              offset=operand.get("offset_alma", 0.85), sigma=operand.get("sigma", 6.0))
        elif kind == "stdev":
            series = ind.stdev(self._src(source), period)
        elif kind == "alma_sd_supertrend":
            stl, direction = ind.alma_sd_supertrend(
                self.close,
                factor=operand.get("factor", 1.8), sdlen=operand.get("sdlen", 33),
                almalen=operand.get("almalen", 35), almasig=operand.get("almasig", 4.0),
                almaoffset=operand.get("almaoffset", 0.85),
            )
            series = direction if operand.get("line") == "direction" else stl
        else:
            raise ValueError(f"Unknown indicator: {kind}")

        # Optional linear transform: value * mult + add  (e.g. 0.9 * 52w-high,
        # or 1.5 * avg-volume). Applied to non-None entries only.
        mult = operand.get("mult")
        add = operand.get("add")
        if mult is not None or add is not None:
            m_, a_ = (mult if mult is not None else 1.0), (add if add is not None else 0.0)
            series = [None if v is None else v * m_ + a_ for v in series]

        self._cache[key] = series
        return series

    def at(self, operand, offset: int = 0):
        series = self.resolve(operand)
        idx = len(series) - 1 - offset - (operand.get("offset", 0) if isinstance(operand, dict) else 0)
        if idx < 0 or idx >= len(series):
            return None
        return series[idx]


# ---- evaluation -----------------------------------------------------------
_OPS = {
    ">": lambda a, b: a > b,
    ">=": lambda a, b: a >= b,
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
    "==": lambda a, b: a == b,
}


def _eval_condition(cond: Dict, s: Series) -> Optional[bool]:
    op = cond["op"]
    left, right = cond["left"], cond["right"]
    if op in ("cross_above", "cross_below"):
        ln, rn = s.at(left, 0), s.at(right, 0)
        lp, rp = s.at(left, 1), s.at(right, 1)
        if None in (ln, rn, lp, rp):
            return None
        return (lp <= rp and ln > rn) if op == "cross_above" else (lp >= rp and ln < rn)
    a, b = s.at(left, 0), s.at(right, 0)
    if a is None or b is None:
        return None
    return _OPS[op](a, b)


def _eval_node(node: Dict, s: Series) -> Optional[bool]:
    if "all" in node:
        results = [_eval_node(n, s) for n in node["all"]]
        if any(r is None for r in results):
            return None
        return all(results)
    if "any" in node:
        results = [_eval_node(n, s) for n in node["any"]]
        if all(r is None for r in results):
            return None
        return any(r for r in results if r is not None)
    return _eval_condition(node, s)


def evaluate(strategy: Dict, bars: List[Dict]) -> Optional[bool]:
    """Evaluate one strategy against a stock's price bars (oldest->newest).

    Returns True (pass), False (fail), or None (not enough data / indeterminate).
    """
    if not bars:
        return None
    s = Series(bars)
    rules = strategy.get("rules")
    if not rules:
        return None
    return _eval_node(rules, s)


def _first_left(node: Dict):
    """The 'main' operand of a rule = the left side of its first condition.

    Used as the cell's display value when a strategy doesn't declare an explicit
    `display` operand.
    """
    if not isinstance(node, dict):
        return None
    if "all" in node and node["all"]:
        return _first_left(node["all"][0])
    if "any" in node and node["any"]:
        return _first_left(node["any"][0])
    return node.get("left")


def evaluate_full(strategy: Dict, bars: List[Dict]) -> Dict:
    """Evaluate a strategy and return its cell state + display value.

    state is one of: "green" (pass), "red" (fail), "blue" (neutral / no signal),
    "na" (not enough data).

    Two strategy shapes are supported:
      * Binary  — has `rules`: True -> green, False -> red, None -> na.
      * Tristate — has `signal: {green: <group>, red: <group>}`: green group is
        checked first, then red; if neither matches it's blue; if undeterminable
        (insufficient history) it's na.
    """
    if not bars:
        return {"state": "na", "value": None}
    s = Series(bars)

    if "signal" in strategy:
        sig = strategy["signal"]
        g = _eval_node(sig.get("green"), s) if sig.get("green") else None
        r = _eval_node(sig.get("red"), s) if sig.get("red") else None
        if g:
            state = "green"
        elif r:
            state = "red"
        elif g is None or r is None:
            state = "na"
        else:
            state = "blue"
        disp_fallback = _first_left(sig.get("green")) or _first_left(sig.get("red"))
    else:
        rules = strategy.get("rules")
        passed = _eval_node(rules, s) if rules else None
        state = "na" if passed is None else ("green" if passed else "red")
        disp_fallback = _first_left(rules)

    disp = strategy.get("display") or disp_fallback
    val = s.at(disp, 0) if disp else None
    if val is not None:
        val = round(val, 2) if abs(val) < 1000 else round(val)
    return {"state": state, "value": val}


def score(states: Dict[str, str], strategies: List[Dict]) -> Dict:
    """Weighted % of criteria met = 100 * sum(weight of green) / sum(green+red weight).

    green -> counts toward numerator and denominator (a met criterion).
    red   -> counts toward denominator only (a definite fail).
    blue / na -> excluded from both (neutral or insufficient data), so they don't
                 unfairly drag the score down.
    """
    num = den = 0.0
    counted = 0
    for st in strategies:
        s = states.get(st["id"])
        w = float(st.get("weight", 1) or 0)
        if s == "green":
            num += w
            den += w
            counted += 1
        elif s == "red":
            den += w
            counted += 1
        # blue, na -> skip
    pct = round(100.0 * num / den, 1) if den > 0 else None
    return {"score": pct, "passed_weight": round(num, 2), "total_weight": round(den, 2),
            "evaluated": counted}
