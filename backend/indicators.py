"""Pure-Python technical indicators (no numpy/pandas dependency).

Each function takes a list of floats (oldest -> newest) and returns a list of the
same length, left-padded with None during the warm-up period. Aligning outputs to
the input length lets the rule engine read any indicator at a given bar offset
(0 = latest bar, 1 = previous bar, …) for crossover logic.
"""
from __future__ import annotations

import math
from typing import List, Optional, Tuple

Num = Optional[float]


def sma(values: List[float], period: int) -> List[Num]:
    out: List[Num] = [None] * len(values)
    if period <= 0:
        return out
    run = 0.0
    for i, v in enumerate(values):
        run += v
        if i >= period:
            run -= values[i - period]
        if i >= period - 1:
            out[i] = run / period
    return out


def ema(values: List[float], period: int) -> List[Num]:
    out: List[Num] = [None] * len(values)
    if period <= 0 or len(values) < period:
        return out
    k = 2.0 / (period + 1)
    # Seed with the SMA of the first `period` values.
    seed = sum(values[:period]) / period
    out[period - 1] = seed
    prev = seed
    for i in range(period, len(values)):
        prev = values[i] * k + prev * (1 - k)
        out[i] = prev
    return out


def rsi(values: List[float], period: int = 14) -> List[Num]:
    """Wilder's RSI."""
    n = len(values)
    out: List[Num] = [None] * n
    if n <= period:
        return out
    gains = 0.0
    losses = 0.0
    for i in range(1, period + 1):
        ch = values[i] - values[i - 1]
        gains += max(ch, 0.0)
        losses += max(-ch, 0.0)
    avg_gain = gains / period
    avg_loss = losses / period
    out[period] = 100.0 if avg_loss == 0 else 100.0 - 100.0 / (1 + avg_gain / avg_loss)
    for i in range(period + 1, n):
        ch = values[i] - values[i - 1]
        gain = max(ch, 0.0)
        loss = max(-ch, 0.0)
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
        out[i] = 100.0 if avg_loss == 0 else 100.0 - 100.0 / (1 + avg_gain / avg_loss)
    return out


def macd(values: List[float], fast: int = 12, slow: int = 26, signal: int = 9):
    """Return (macd_line, signal_line, histogram), each aligned to `values`."""
    ema_fast = ema(values, fast)
    ema_slow = ema(values, slow)
    macd_line: List[Num] = [
        (f - s) if (f is not None and s is not None) else None
        for f, s in zip(ema_fast, ema_slow)
    ]
    # Signal = EMA of the (non-None) macd_line, re-aligned to full length.
    valid = [(i, v) for i, v in enumerate(macd_line) if v is not None]
    sig_line: List[Num] = [None] * len(values)
    if len(valid) >= signal:
        idxs = [i for i, _ in valid]
        vals = [v for _, v in valid]
        sig_vals = ema(vals, signal)
        for j, i in enumerate(idxs):
            sig_line[i] = sig_vals[j]
    hist: List[Num] = [
        (m - s) if (m is not None and s is not None) else None
        for m, s in zip(macd_line, sig_line)
    ]
    return macd_line, sig_line, hist


def roc(values: List[float], period: int) -> List[Num]:
    """Rate of change (%) over `period` bars."""
    out: List[Num] = [None] * len(values)
    for i in range(period, len(values)):
        base = values[i - period]
        if base:
            out[i] = (values[i] / base - 1.0) * 100.0
    return out


def _ema_aligned(series: List[Num], period: int) -> List[Num]:
    """EMA over a series that may have leading None (warm-up), re-aligned to length."""
    out: List[Num] = [None] * len(series)
    first = next((i for i, v in enumerate(series) if v is not None), None)
    if first is None:
        return out
    vals = [v for v in series[first:]]
    # carry forward across any interior gaps (shouldn't normally occur)
    prev = None
    filled = []
    for v in vals:
        v = prev if v is None else v
        filled.append(v)
        prev = v
    e = ema([float(v) for v in filled], period)
    for j, val in enumerate(e):
        out[first + j] = val
    return out


def _stoch_self(series: List[Num], length: int) -> List[Num]:
    """Pine-style stoch(x,x,x,length) = 100*(x-lowest)/(highest-lowest), self-sourced.

    Mirrors nz(fixnan(...)): on a zero range (highest==lowest) hold the previous
    value; before any value exists, use 0.
    """
    out: List[Num] = [None] * len(series)
    last: Optional[float] = None
    for i in range(len(series)):
        if series[i] is None or i - length + 1 < 0:
            continue
        window = series[i - length + 1 : i + 1]
        if any(w is None for w in window):
            continue
        hi, lo = max(window), min(window)
        if hi == lo:
            out[i] = last if last is not None else 0.0
        else:
            out[i] = 100.0 * (series[i] - lo) / (hi - lo)
            last = out[i]
    return out


def stc(values: List[float], fast: int = 23, slow: int = 50, cycle: int = 10,
        d1: int = 3, d2: int = 3) -> List[Num]:
    """Schaff Trend Cycle (Alex Orekhov / 'everget' formulation), bounded 0..100.

    macd = EMA(fast) - EMA(slow)
    k    = stoch(macd, cycle);  d  = EMA(k, d1)
    kd   = stoch(d,   cycle);  stc = clamp(EMA(kd, d2), 0, 100)
    """
    ema_fast = ema(values, fast)
    ema_slow = ema(values, slow)
    macd_line: List[Num] = [
        (f - s) if (f is not None and s is not None) else None
        for f, s in zip(ema_fast, ema_slow)
    ]
    k = _stoch_self(macd_line, cycle)
    d = _ema_aligned(k, d1)
    kd = _stoch_self(d, cycle)
    raw = _ema_aligned(kd, d2)
    return [None if v is None else max(min(v, 100.0), 0.0) for v in raw]


def stdev(values: List[float], length: int) -> List[Num]:
    """Population standard deviation over `length` bars (matches Pine ta.stdev default)."""
    out: List[Num] = [None] * len(values)
    for i in range(length - 1, len(values)):
        w = values[i - length + 1 : i + 1]
        mean = sum(w) / length
        var = sum((x - mean) ** 2 for x in w) / length
        out[i] = var ** 0.5
    return out


def alma(values: List[float], length: int, offset: float = 0.85, sigma: float = 6.0) -> List[Num]:
    """Arnaud Legoux Moving Average (matches Pine ta.alma)."""
    out: List[Num] = [None] * len(values)
    if length <= 0:
        return out
    m = offset * (length - 1)
    s = length / sigma
    w = [math.exp(-((i - m) ** 2) / (2 * s * s)) for i in range(length)]
    norm = sum(w)
    for t in range(length - 1, len(values)):
        window = values[t - length + 1 : t + 1]  # oldest -> newest
        out[t] = sum(window[i] * w[i] for i in range(length)) / norm
    return out


def alma_sd_supertrend(
    close: List[float], factor: float = 1.8, sdlen: int = 33,
    almalen: int = 35, almasig: float = 4.0, almaoffset: float = 0.85,
) -> Tuple[List[Num], List[Num]]:
    """ALMA SD SuperTrend (© oquant). Returns (supertrend_line, direction).

    Bands = ALMA ± factor * stdev(close, sdlen), then a SuperTrend-style ratchet:
    the band only loosens in the trend direction, and direction flips when price
    closes through the active band. direction = -1 (long/bullish) or +1 (short).
    """
    n = len(close)
    a = alma(close, almalen, almaoffset, almasig)
    sd = stdev(close, sdlen)
    upper: List[Num] = [None] * n
    lower: List[Num] = [None] * n
    st: List[Num] = [None] * n
    direction: List[Num] = [None] * n
    for t in range(n):
        if a[t] is None or sd[t] is None:
            continue
        ub = a[t] + factor * sd[t]
        lb = a[t] - factor * sd[t]
        prev_ub = upper[t - 1] if t > 0 and upper[t - 1] is not None else ub
        prev_lb = lower[t - 1] if t > 0 and lower[t - 1] is not None else lb
        c1 = close[t - 1] if t > 0 else close[t]
        ub_adj = ub if (ub < prev_ub or c1 > prev_ub) else prev_ub
        lb_adj = lb if (lb > prev_lb or c1 < prev_lb) else prev_lb
        upper[t], lower[t] = ub_adj, lb_adj
        prev_st = st[t - 1] if t > 0 else None
        sd_prev = sd[t - 1] if t > 0 else None
        if sd_prev is None:
            d = 1
        elif prev_st is not None and prev_st == prev_ub:
            d = -1 if close[t] > ub_adj else 1
        else:
            d = 1 if close[t] < lb_adj else -1
        direction[t] = d
        st[t] = lb_adj if d == -1 else ub_adj
    return st, direction


def _sma_aligned(series: List[Num], period: int) -> List[Num]:
    """SMA over a series that may contain leading None; computes only where the
    full window is valid. Used to smooth Stochastic RSI."""
    out: List[Num] = [None] * len(series)
    for i in range(len(series)):
        start = i - period + 1
        if start < 0:
            continue
        w = series[start : i + 1]
        if any(x is None for x in w):
            continue
        out[i] = sum(w) / period
    return out


def stoch_rsi(close: List[float], rsi_len: int = 14, stoch_len: int = 14,
              k_smooth: int = 3, d_smooth: int = 3):
    """Stochastic RSI (TradingView formulation). Returns (%K, %D), each 0..100.

    StochRSI = (RSI - min(RSI, stoch_len)) / (max(RSI, stoch_len) - min(RSI, stoch_len))
    %K = SMA(StochRSI*100, k_smooth);  %D = SMA(%K, d_smooth)
    """
    r = rsi(close, rsi_len)
    n = len(close)
    raw: List[Num] = [None] * n
    for i in range(n):
        if r[i] is None:
            continue
        start = i - stoch_len + 1
        if start < 0 or any(r[j] is None for j in range(start, i + 1)):
            continue
        window = r[start : i + 1]
        hi, lo = max(window), min(window)
        raw[i] = 0.0 if hi == lo else (r[i] - lo) / (hi - lo) * 100.0
    k = _sma_aligned(raw, k_smooth)
    d = _sma_aligned(k, d_smooth)
    return k, d


def ema_slope_deg(values: List[float], period: int = 9, lookback: int = 5) -> List[Num]:
    """Slope of an EMA expressed as a reproducible angle in degrees.

    Uses the standard "moving-average slope angle" convention: the average
    *percent* change per bar of the EMA over `lookback` bars, then
    angle = degrees(atan(percent_per_bar)). On this scale:
        ~0.27%/bar -> 15deg,  ~1.0%/bar -> 45deg,  ~1.73%/bar -> 60deg.
    Independent of chart zoom.
    """
    e = ema(values, period)
    out: List[Num] = [None] * len(values)
    for t in range(len(values)):
        if t - lookback < 0 or e[t] is None or e[t - lookback] is None or not e[t]:
            continue
        pct_per_bar = (e[t] - e[t - lookback]) / lookback / e[t] * 100.0
        out[t] = math.degrees(math.atan(pct_per_bar))
    return out


def ema_cross_age(values: List[float], fast: int = 9, slow: int = 21,
                  direction: str = "up") -> List[Num]:
    """Bars since the EMA(fast)/EMA(slow) last crossed in `direction`.

    direction 'up'  = fast crossing above slow (bullish / golden cross).
    direction 'down' = fast crossing below slow (bearish / death cross).
    Returns a large number (1e9) before any such cross. Test `<= N` for
    "crossed within the last N bars".
    """
    ef = ema(values, fast)
    es = ema(values, slow)
    n = len(values)
    out: List[Num] = [None] * n
    last = None
    for t in range(n):
        if t > 0 and None not in (ef[t], es[t], ef[t - 1], es[t - 1]):
            up = ef[t] > es[t] and ef[t - 1] <= es[t - 1]
            down = ef[t] < es[t] and ef[t - 1] >= es[t - 1]
            if (direction == "up" and up) or (direction == "down" and down):
                last = t
        out[t] = (t - last) if last is not None else 1e9
    return out


def _classify_bottom(seg: List[float], depth_tol: float, sep: float,
                     recent_turn: int, rise_margin: float, flat_band: float,
                     oversold: float, mid: float, overbought: float) -> float:
    """Classify the StochRSI shape in `seg` (oldest->newest, current = seg[-1]).

    Returns 0 none, 1 double bottom, 2 rounded bottom (oversold), 3 rounded near top.

    Zones use the standard StochRSI bands (oversold ~20, mid 50, overbought 80).
    Recency: the turn must be fresh — %K is rising now, hasn't pushed to overbought,
    and the relevant low occurred within the last `recent_turn` bars.
    """
    w = len(seg)
    if w < 6:
        return 0.0
    if seg[-1] <= seg[-2]:           # must be turning up now
        return 0.0
    cur = seg[-1]
    if cur >= overbought:            # already surged -> signal stale
        return 0.0

    def bars_since_below(level: float) -> int:
        for j in range(w - 1, -1, -1):
            if seg[j] <= level:
                return (w - 1) - j
        return 10 ** 9

    troughs = [i for i in range(1, w - 1) if seg[i] < seg[i - 1] and seg[i] <= seg[i + 1]]

    # Double bottom (any level): two similar troughs separated by a peak, the
    # second one recent, and %K now lifting off it.
    if len(troughs) >= 2:
        t1, t2 = troughs[-2], troughs[-1]
        if abs(seg[t1] - seg[t2]) <= depth_tol:
            peak = max(seg[t1 : t2 + 1])
            if peak - max(seg[t1], seg[t2]) >= sep and (w - 1) - t2 <= recent_turn \
               and cur >= seg[t2] + rise_margin:
                return 1.0

    # Rounded valley: flat-ish base, smooth, now curling up.
    minv = min(seg)
    p = seg.index(minv)
    base_bars = sum(1 for v in seg if v <= minv + flat_band)
    max_jump = max(abs(seg[i] - seg[i - 1]) for i in range(1, w))
    if base_bars >= 3 and max_jump <= 40 and cur >= minv + rise_margin:
        # Rounded bottom in the oversold zone, reached oversold recently.
        if minv <= oversold and bars_since_below(oversold) <= recent_turn:
            return 2.0
        # Rounded bottom near the top: valley sits in the upper zone, and recent.
        if minv >= mid and (w - 1) - p <= recent_turn:
            return 3.0
    return 0.0


def _classify_double(seg: List[float], recent_turn: int, depth_tol: float, sep: float) -> float:
    """Detect a StochRSI double bottom (+1) or double top (-1) that completed within
    the last `recent_turn` bars; else 0.

    Double bottom: two troughs of similar depth separated by a higher peak, the
    second trough confirmed (a local min, so it has turned up) within the last
    `recent_turn` bars. Double top is the mirror (two similar peaks, a lower trough
    between, second peak confirmed within the window).
    """
    w = len(seg)
    if w < 5:
        return 0.0
    troughs = [i for i in range(1, w - 1) if seg[i] < seg[i - 1] and seg[i] < seg[i + 1]]
    peaks = [i for i in range(1, w - 1) if seg[i] > seg[i - 1] and seg[i] > seg[i + 1]]

    # Double bottom -> green (+1)
    for t2 in [i for i in troughs if 1 <= (w - 1) - i <= recent_turn][::-1]:
        for t1 in [x for x in troughs if x < t2]:
            if abs(seg[t1] - seg[t2]) <= depth_tol:
                peak = max(seg[t1 : t2 + 1])
                if peak - max(seg[t1], seg[t2]) >= sep:
                    return 1.0

    # Double top -> red (-1)
    for p2 in [i for i in peaks if 1 <= (w - 1) - i <= recent_turn][::-1]:
        for p1 in [x for x in peaks if x < p2]:
            if abs(seg[p1] - seg[p2]) <= depth_tol:
                trough = min(seg[p1 : p2 + 1])
                if min(seg[p1], seg[p2]) - trough >= sep:
                    return -1.0
    return 0.0


def stochrsi_double(close: List[float], window: int = 20, recent_turn: int = 2,
                    depth_tol: float = 12.0, sep: float = 8.0, rsi_len: int = 14,
                    stoch_len: int = 14, k_smooth: int = 3, d_smooth: int = 3) -> List[Num]:
    """Per-bar StochRSI double-pattern code: +1 double bottom, -1 double top, 0 none,
    where the pattern completed within the last `recent_turn` bars."""
    k, _ = stoch_rsi(close, rsi_len, stoch_len, k_smooth, d_smooth)
    n = len(close)
    out: List[Num] = [None] * n
    for t in range(n):
        start = t - window + 1
        if start < 0 or any(k[j] is None for j in range(start, t + 1)):
            continue
        out[t] = _classify_double(k[start : t + 1], recent_turn, depth_tol, sep)
    return out


def stochrsi_bottom(close: List[float], window: int = 20, rsi_len: int = 14,
                    stoch_len: int = 14, k_smooth: int = 3, d_smooth: int = 3,
                    depth_tol: float = 12.0, sep: float = 8.0, recent_turn: int = 7,
                    rise_margin: float = 4.0, flat_band: float = 10.0,
                    oversold: float = 20.0, mid: float = 50.0, overbought: float = 80.0) -> List[Num]:
    """Per-bar bottoming-pattern code on the StochRSI %K line.

    0 = none, 1 = double bottom, 2 = rounded bottom (oversold), 3 = rounded bottom
    near the top. Test `> 0` to mean "a fresh bottoming pattern formed".
    """
    k, _ = stoch_rsi(close, rsi_len, stoch_len, k_smooth, d_smooth)
    n = len(close)
    out: List[Num] = [None] * n
    for t in range(n):
        start = t - window + 1
        if start < 0 or any(k[j] is None for j in range(start, t + 1)):
            continue
        out[t] = _classify_bottom(k[start : t + 1], depth_tol, sep, recent_turn,
                                  rise_margin, flat_band, oversold, mid, overbought)
    return out


def stc_turn_price(close: List[float], fast: int = 23, slow: int = 50, cycle: int = 10,
                   d1: int = 3, d2: int = 3) -> List[Num]:
    """Close price captured at each STC 'turn-green' event, held forward.

    'Green' = STC rising (STC[t] > STC[t-1]). A turn-green event is the first rising
    bar after a non-rising stretch. At that bar we record the close; the value is
    carried forward until the next turn-green. Before any event, value is None.
    """
    s = stc(close, fast, slow, cycle, d1, d2)
    n = len(close)
    out: List[Num] = [None] * n
    last_price: Num = None
    for t in range(n):
        if t >= 1 and s[t] is not None and s[t - 1] is not None:
            green = s[t] > s[t - 1]
            green_prev = (t >= 2 and s[t - 1] is not None and s[t - 2] is not None
                          and s[t - 1] > s[t - 2])
            if green and not green_prev:
                last_price = close[t]
        out[t] = last_price
    return out


def fvg(high: List[float], low: List[float], close: List[float],
        lookback: int = 20, recent_tap: int = 3, min_gap_pct: float = 0.5):
    """Fair Value Gap (3-candle imbalance) mitigation detector.

    Bullish FVG at bar j: high[j-2] < low[j] -> unfilled zone (high[j-2] .. low[j]).
    Signal +1 when, at bar t, a bullish FVG formed within `lookback` bars is still
    unfilled (price hasn't *closed* below the gap bottom), price has tapped back
    into the zone within the last `recent_tap` bars, and currently closes above the
    gap bottom (holding it as support). Bearish FVG (-1) is the mirror.

    Returns (signal, level) where level is the mid-price of the active gap zone.
    """
    n = len(close)
    sig: List[Num] = [0.0] * n
    lvl: List[Num] = [None] * n
    for t in range(n):
        s = 0.0; L = None
        lo_j = max(2, t - lookback)
        # --- bullish FVG acting as support ---
        for j in range(t, lo_j - 1, -1):
            if j - 2 < 0:
                break
            if high[j - 2] < low[j]:
                gl, gh = high[j - 2], low[j]          # gap bottom, gap top
                if (gh - gl) / ((gh + gl) / 2.0) * 100.0 < min_gap_pct:
                    continue                           # gap too small to matter
                if any(close[m] < gl for m in range(j, t + 1)):
                    continue                           # gap invalidated (closed below)
                tap_from = max(j + 1, t - recent_tap + 1)
                tapped = any(low[m] <= gh for m in range(tap_from, t + 1))
                if tapped and close[t] >= gl:
                    s = 1.0; L = (gl + gh) / 2.0; break
        # --- bearish FVG acting as resistance ---
        if s == 0.0:
            for j in range(t, lo_j - 1, -1):
                if j - 2 < 0:
                    break
                if low[j - 2] > high[j]:
                    gl_b, gh_b = high[j], low[j - 2]   # gap bottom, gap top
                    if (gh_b - gl_b) / ((gh_b + gl_b) / 2.0) * 100.0 < min_gap_pct:
                        continue
                    if any(close[m] > gh_b for m in range(j, t + 1)):
                        continue
                    tap_from = max(j + 1, t - recent_tap + 1)
                    tapped = any(high[m] >= gl_b for m in range(tap_from, t + 1))
                    if tapped and close[t] <= gh_b:
                        s = -1.0; L = (gl_b + gh_b) / 2.0; break
        sig[t] = s; lvl[t] = L
    return sig, lvl


def highest(values: List[float], period: int) -> List[Num]:
    out: List[Num] = [None] * len(values)
    for i in range(len(values)):
        if i >= period - 1:
            out[i] = max(values[i - period + 1 : i + 1])
    return out


def lowest(values: List[float], period: int) -> List[Num]:
    out: List[Num] = [None] * len(values)
    for i in range(len(values)):
        if i >= period - 1:
            out[i] = min(values[i - period + 1 : i + 1])
    return out
