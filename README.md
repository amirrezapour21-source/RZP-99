# RZP-99

Independent cryptocurrency signal-generation bot.

## Scope
- Signal generation only; no live order execution.
- Deterministic, close-confirmed candidate signals.
- No fabricated order-flow, funding, open-interest, or news data.
- Any strategy evaluation must include fees, spread, slippage, liquidity, and out-of-sample validation.

## Initial research candidate: pullback rejection
The first candidate checks a fast/slow EMA trend, a prior-candle pullback to the fast EMA, a latest-candle close beyond the prior candle extreme, and volume at or above the preceding-window average. Stop placement is beyond the pullback candle plus an ATR buffer; target distance is a configurable risk multiple.

This is an unvalidated hypothesis, not a proven strategy. Defaults are not optimized. No exchange, timeframe, market-data provider, or notification transport has been selected. The engine consumes chronological OHLCV candles from an adapter.

## Historical data input
The provider-neutral CSV loader accepts exactly these headers:
`timestamp,open,high,low,close,volume`

Timestamps must be ISO-8601 and include a timezone (UTC recommended). Rows must already be strictly chronological; the loader never silently sorts, fills missing candles, or invents zero-volume bars. Missing intervals are preserved because some exchange feeds omit intervals with no trades. Invalid rows are rejected with their row number. Use identical symbol, market type, timeframe, and candle conventions when comparing datasets.

## Security
- Never commit API keys, bot tokens, passwords, or .env files.
- Use GitHub Actions Secrets for automation credentials.
- Keep local .env excluded through .gitignore.

## Tests
Run with: PYTHONPATH=src python -m pytest -q
