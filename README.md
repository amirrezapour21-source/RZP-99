# RZP-99

Independent cryptocurrency signal-generation bot.

## Scope
- Signal generation only; no live order execution.
- Deterministic, close-confirmed candidate signals.
- No fabricated order-flow, funding, open-interest, or news data.
- Any strategy evaluation must include fees, spread, slippage, liquidity, and out-of-sample validation.

## Initial research candidate: pullback rejection
The first candidate checks a fast/slow EMA trend, a prior-candle pullback to the fast EMA, a latest-candle close beyond the prior candle extreme, and volume at or above the preceding-window average. Stop placement is beyond the pullback candle plus an ATR buffer; target distance is a configurable risk multiple.

This is an unvalidated hypothesis, not a proven strategy. Defaults are not optimized. The signal engine remains exchange-agnostic.

## Historical data input
The provider-neutral CSV loader accepts exactly these headers:

`timestamp,open,high,low,close,volume`

Timestamps must be ISO-8601 and include a timezone (UTC recommended). Rows must already be strictly chronological; the loader never silently sorts, fills missing candles, or invents zero-volume bars. Missing intervals are preserved because exchange feeds may omit intervals with no trades. Invalid rows are rejected with their row number.

## Download public KuCoin Futures candles
The optional public-data adapter uses KuCoin Futures' unauthenticated kline endpoint. Example for BTC perpetual, hourly candles:

```bash
PYTHONPATH=src python -m rzp99.kucoin_futures --symbol XBTUSDTM --granularity 60 --start 2025-01-01T00:00:00Z --end 2025-02-01T00:00:00Z --output data/btcusdtm_1h.csv
```

The downloader requests windows of at most 500 candle intervals and continues within a window when the endpoint returns fewer rows than requested, so a lower effective server-side page cap does not silently skip history. It sorts results chronologically, rejects conflicting duplicates and out-of-page data, and preserves missing intervals. KuCoin states that kline data can be incomplete when no ticks occur. Choose a completed end boundary; the downloader does not silently remove a currently forming candle. Confirm the contract and timeframe before comparing results across markets.

## Run a reproducible backtest
```bash
PYTHONPATH=src python -m rzp99.backtest_cli data/btcusdtm_1h.csv --symbol XBTUSDTM
```

Optional assumptions can be made explicit:

```bash
PYTHONPATH=src python -m rzp99.backtest_cli data/btcusdtm_1h.csv --symbol XBTUSDTM --fee-bps 5 --slippage-bps 2 --max-holding-bars 24
```

The command prints a JSON summary and individual trades. Fee and slippage defaults are placeholders, not measured exchange costs. The model does not yet simulate spread, order-book depth, market impact, partial fills, funding, or liquidation. Do not interpret its output as live execution performance.

## Validation discipline
Keep chronological train/validation/test periods separate. Do not tune parameters on the final holdout. Compare multiple market regimes and symbols only after data conventions are aligned. Include realistic costs and inspect trade count, exposure, drawdown, and sensitivity—not win rate alone. A positive backtest is a screening result, not proof of an edge.

## Security
- Never commit API keys, bot tokens, passwords, or .env files.
- Use GitHub Actions Secrets for automation credentials.
- Keep local .env excluded through .gitignore.

## Tests
Run with: `PYTHONPATH=src python -m pytest -q`
