# RZP-99 — Crypto Sniper

Simple **signal-only** KuCoin scanner. It never places trades.

## Strategy
- 1H EMA trend determines direction.
- A recent 15m volume-backed spike must match that direction.
- Wait for a 20–75% pullback and a continuation candle.
- Confirm basic order-book pressure and nearby swing liquidity.
- Reject late entries after an extended spike; calculate stop, TP1 and TP2.
- Pause signals on fresh high-impact crypto or macro headlines. If all news feeds are unavailable, pause because news risk is unknown.

## Run
Python 3.10+; no third-party packages or KuCoin API key required for public data.
1. Copy `.env.example` to `.env`.
2. Add Telegram token and chat ID if notifications are wanted.
3. Run `python crypto_sniper_bot.py`.

This is an initial live-observation strategy, not a proven profitable system. RSS is a basic headline filter, not a full economic calendar. Order-book depth is a snapshot, not executed order flow. The bot only sends signals; it does not execute trades.
