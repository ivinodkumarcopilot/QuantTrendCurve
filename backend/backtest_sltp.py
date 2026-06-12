"""Portfolio backtest of Strategy 3 (STC Turn + ALMA Long) under different exits.

Entry: GREEN (STC crossed up through 25 within last 3 bars AND ALMA-SD SuperTrend
rising). Enter long at the NEXT bar's open. Compares exit schemes:
  - fixed %  stop/target (e.g. 1%/2%)
  - ATR-based stop/target (e.g. 1.5x / 3x ATR)
  - signal exit (hold until RED), as a baseline
Gap-aware fills; round-trip commission deducted.
Signals/series are precomputed once per stock, then all variants are simulated.
"""
from __future__ import annotations
import db, indicators as ind

COMMISSION = 0.10
BARS = 1200
ATR_LEN = 14


def atr(high, low, close, n=ATR_LEN):
    tr = [None] * len(close)
    for i in range(len(close)):
        if i == 0:
            tr[i] = high[i] - low[i]
        else:
            tr[i] = max(high[i] - low[i], abs(high[i] - close[i-1]), abs(low[i] - close[i-1]))
    out = [None] * len(close)
    run = 0.0
    for i in range(len(close)):
        run += tr[i]
        if i == n - 1:
            out[i] = run / n
        elif i >= n:
            out[i] = (out[i-1] * (n-1) + tr[i]) / n   # Wilder
    return out


def precompute():
    data = []
    for s in db.list_stocks():
        if not db.latest_price_date(s["id"]):
            continue
        b = db.get_recent_bars(s["id"], BARS)
        if len(b) < 200:
            continue
        close = [x["close"] for x in b]; high = [x["high"] for x in b]
        low = [x["low"] for x in b]; opn = [x["open"] for x in b]
        stc = ind.stc(close); stl, _ = ind.alma_sd_supertrend(close)
        a = atr(high, low, close)
        n = len(b)
        green = [False]*n; red = [False]*n
        for t in range(n):
            str_rise = stl[t] is not None and stl[t-1] is not None and stl[t] > stl[t-1]
            str_fall = stl[t] is not None and stl[t-1] is not None and stl[t] < stl[t-1]
            cu = cd = False
            for k in range(3):
                aa, bb = t-k, t-k-1
                if bb < 0 or stc[aa] is None or stc[bb] is None:
                    continue
                if stc[aa] > 25 and stc[bb] <= 25: cu = True
                if stc[aa] < 75 and stc[bb] >= 75: cd = True
            green[t] = cu and str_rise
            red[t] = cd and str_fall
        data.append((close, high, low, opn, a, green, red))
    return data


def simulate(data, mode, p1=0.0, p2=0.0):
    """mode: 'fixed' (p1=stop%, p2=tp%), 'atr' (p1=stop mult, p2=tp mult), 'signal'."""
    rets = []
    for close, high, low, opn, a, green, red in data:
        n = len(close); i = 0
        while i < n - 1:
            if not green[i]:
                i += 1; continue
            entry = opn[i+1]
            if mode == "fixed":
                sl = entry*(1-p1/100); tp = entry*(1+p2/100)
            elif mode == "atr":
                av = a[i] if a[i] else entry*0.02
                sl = entry - p1*av; tp = entry + p2*av
            if mode == "target":
                tp = entry*(1+p2/100)
            ret = None; j = i+1
            while j < n:
                if mode == "target":   # target only, no stop
                    if high[j] >= tp:
                        px = max(opn[j], tp) if opn[j] > tp else tp
                        ret = (px-entry)/entry*100; break
                elif mode == "signal":
                    if red[j]:
                        ret = (opn[j+1] - entry)/entry*100 if j+1 < n else (close[j]-entry)/entry*100
                        break
                else:
                    if low[j] <= sl:
                        px = min(opn[j], sl) if opn[j] < sl else sl
                        ret = (px-entry)/entry*100; break
                    if high[j] >= tp:
                        px = max(opn[j], tp) if opn[j] > tp else tp
                        ret = (px-entry)/entry*100; break
                j += 1
            if ret is None:
                ret = (close[-1]-entry)/entry*100; j = n-1
            rets.append(ret - COMMISSION); i = j+1
    return rets


def stats(rets):
    n = len(rets)
    if not n: return None
    wins=[r for r in rets if r>0]; losses=[r for r in rets if r<=0]
    aw=sum(wins)/len(wins) if wins else 0; al=sum(losses)/len(losses) if losses else 0
    return dict(trades=n, win=len(wins)/n*100, aw=aw, al=al,
                exp=sum(rets)/n, tot=sum(rets), rr=(aw/abs(al)) if al else 0)


if __name__ == "__main__":
    data = precompute()
    variants = [
        ("SL10% / TP5%", "fixed", 10, 5), ("SL8% / TP5%", "fixed", 8, 5), ("SL10% / TP10%", "fixed", 10, 10),
        ("target +5% only", "target", 0, 5), ("signal exit", "signal", 0, 0),
    ]
    print(f"{'exit':<14}{'trades':>8}{'win%':>7}{'avgWin':>8}{'avgLoss':>8}{'expect%':>9}{'totRet%':>9}{'RR':>6}")
    for name, mode, a, c in variants:
        st = stats(simulate(data, mode, a, c))
        if st:
            print(f"{name:<14}{st['trades']:>8}{st['win']:>7.1f}{st['aw']:>8.2f}{st['al']:>8.2f}"
                  f"{st['exp']:>9.3f}{st['tot']:>9.0f}{st['rr']:>6.2f}")
