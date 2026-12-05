# Pullback Rejection Candidate — Historical Screen

**Date:** 2026-12-05  
**Workflow run:** [Historical Data Validation and Split Backtest #3](https://github.com/amirrezapour21-source/RZP-99/actions/runs/47501309076)  
**Commit:** `49f3b1ab08874f3bb6228172a5da30bb13a5a065`  
**Artifact:** `kucoin-btc-1h-split-backtest` (raw CSV, data-quality report, split metrics)

## Scope and data quality

- Instrument: KuCoin Futures `XBTUSDTM`
- Timeframe: 1 hour
- Inclusive data range: 2025-01-01 00:00 UTC through 2026-12-01 00:00 UTC
- Expected / received: 16,777 / 16,777 candles
- Coverage: 100%; missing intervals: 0
- No synthetic candles were inserted.

The downloader was corrected after the first live run exposed an effective 200-row response cap: the original implementation skipped 300 hourly bars. The adaptive pagination fix was validated by the complete 16,777-candle retrieval and zero-gap check.

## Candidate and execution assumptions

Candidate: `PULLBACK_REJECTION`. Repository defaults were unchanged; no parameter optimization was performed.

- EMA20 / EMA50 trend alignment
- Prior-candle pullback to EMA20
- Close-confirmed rejection beyond the prior candle extreme
- Current volume at least the preceding 20-candle average
- Stop beyond the pullback candle with a 0.25 ATR buffer
- Target at 2R; maximum holding period 24 bars
- Signal at candle close; entry at next candle open
- Conservative stop-first handling when stop and target are both touched in one OHLC candle

Cost scenarios are assumptions, not measured fills:
- Base: 5 bps fee + 2 bps slippage per side
- Stress: 5 bps fee + 10 bps slippage per side

## Chronological results

| Period | Bars | Trades | Win rate | PF (base) | Net R (base) | PF (stress) | Net R (stress) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Train: 2025-01-01 to 2026-01-01 | 8,760 | 225 | 36.44% | 0.691 | -46.64R | 0.501 | -88.54R |
| Validation: 2026-01-01 to 2026-07-01 | 4,344 | 96 | 48.96% | 1.277 | +13.37R | 0.965 | -1.98R |
| Holdout: 2026-07-01 to 2026-12-01 | 3,672 | 73 | 42.47% | 0.793 | -10.15R | 0.540 | -27.95R |

Maximum drawdown (base costs): train -51.51R; validation -7.77R; holdout -19.73R. One holdout position remained open at the end and is excluded from closed-trade performance.

## Diagnostic observations

- Both directions lost money in train: LONG -27.09R; SHORT -19.54R.
- Both directions lost money in holdout: LONG -5.17R; SHORT -4.98R.
- Validation gains were concentrated in SHORT trades (+12.12R versus LONG +1.25R) and disappeared under the stress-cost assumption.
- Stop exits dominated: 119 stops versus 51 targets in train; 38 stops versus 18 targets in holdout.
- A one-month preliminary sample had looked positive, but the longer, gap-free history overturned that impression. The short sample must not be used as evidence of edge.

## Decision

**REJECT this candidate as a basis for further strategy development.** It fails the training period and untouched holdout under base costs, and the validation result is not robust to higher slippage. Do not tune this candidate against the consumed holdout.

The result does not prove that pullback trading as a whole is unviable. It shows that this specific EMA/volume-only implementation has no demonstrated durable edge on BTC Futures 1h.

## Next research direction

Do not rescue the result by sweeping EMA, ATR, or RR parameters. Build a distinct, testable setup hypothesis around:
1. Higher-timeframe structure as a directional filter.
2. Explicit supply/demand zones formed by confirmed pivots and displacement.
3. Liquidity sweep followed by reclaim or a retest reaction, confirmed at candle close.
4. Volume as a participation filter; use buyer/seller aggression, funding, open interest, and order-book evidence only where reliable historical data exists.

The next candidate must be specified before testing, evaluated chronologically with realistic cost sensitivity, and reserved for a genuinely new forward holdout. No live execution is authorized by this report.

## Known model limitations

This OHLCV backtest does not model measured spread, order-book depth, market impact, partial fills, funding, liquidation, or latency. It is a screening model, not an execution simulator or a profitability claim.
