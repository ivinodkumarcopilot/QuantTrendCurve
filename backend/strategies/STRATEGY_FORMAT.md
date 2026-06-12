# Published Strategy Format

This folder holds **published strategy definitions** — one JSON file per strategy.
QuantTrendCurve only *consumes* these; your separate strategy-builder app produces
them. To publish a strategy, drop a `.json` file here (filenames are sorted, so a
numeric prefix like `01_` controls order). The app picks it up on the next request —
no code change needed.

## File schema

```jsonc
{
  "id": "golden_cross",          // unique, stable, lowercase_snake
  "name": "Golden Cross Regime", // display name (sidebar + column header)
  "category": "Trend",           // free-text grouping (Trend, Momentum, Volume…)
  "weight": 1.5,                 // weightage for the score (number >= 0)
  "documentation": "## …",       // Markdown, shown on the Strategies page
  "rules": { /* group */ },       // the pass/fail logic (see below)
  "demo": false                   // optional; true = built-in sample, shown
                                  // only when Demo mode is on. Real published
                                  // strategies omit this or set it false.
}
```

## Rules

A **group** is one of:

```jsonc
{ "all": [ <node>, … ] }   // passes only if EVERY node passes (logical AND)
{ "any": [ <node>, … ] }   // passes if AT LEAST ONE node passes (logical OR)
```

A **node** is either a nested group or a **condition**:

```jsonc
{ "left": <operand>, "op": "<op>", "right": <operand> }
```

`op` ∈ `">"`, `">="`, `"<"`, `"<="`, `"=="`, `"cross_above"`, `"cross_below"`.
`cross_above` / `cross_below` compare the latest bar against the previous bar.

## Operands

A constant number, or an indicator reference:

| Operand | Meaning |
|---|---|
| `{ "indicator": "close" }` (or `open`/`high`/`low`/`volume`) | raw price/volume |
| `{ "indicator": "sma", "period": 50 }` | simple moving average |
| `{ "indicator": "ema", "period": 20 }` | exponential moving average |
| `{ "indicator": "rsi", "period": 14 }` | Wilder RSI |
| `{ "indicator": "roc", "period": 63 }` | rate of change (%) over N bars |
| `{ "indicator": "macd", "line": "macd" }` | MACD line (`macd`/`signal`/`hist`) |
| `{ "indicator": "highest", "period": 252, "source": "close" }` | highest value over N |
| `{ "indicator": "lowest", "period": 20, "source": "low" }` | lowest value over N |
| `{ "value": 50 }` | explicit constant |

**Modifiers** (optional, on any operand):
- `"source": "close"` — which price series feeds the indicator (default `close`).
- `"offset": k` — read the value `k` bars back (0 = latest). Used for slope / lookback.
- `"mult": m`, `"add": a` — linear transform `value * m + a`. E.g. `0.9 × 52-week high`,
  or `1.5 × average volume`.

## Example — "Near 52-Week High"

```json
{
  "id": "near_52w_high",
  "name": "Near 52-Week High",
  "category": "Breakout",
  "weight": 1.5,
  "documentation": "## Near 52-Week High\n\nClose within 10% of the 1-year high.",
  "rules": {
    "all": [
      {
        "left":  { "indicator": "close" },
        "op":    ">=",
        "right": { "indicator": "highest", "period": 252, "source": "close", "mult": 0.90 }
      }
    ]
  }
}
```

## Evaluation & scoring

- Rules are evaluated at the **latest available bar** for each stock.
- A strategy returns **pass / fail / indeterminate**. Indeterminate happens when there
  isn't enough history (e.g. SMA(200) on a stock with 120 bars). Indeterminate cells
  show gray "N/A" in the scanner and are excluded from the score.
- **Score per stock** = `100 × (sum of weights of PASSED strategies) ÷ (sum of weights
  of EVALUATED strategies)` → a 0–100 reading where 100 means every applicable
  strategy passed. Weights are also adjustable live in the Scanner UI.
