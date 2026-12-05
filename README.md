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

## Telegram notifications
1. Create a Telegram bot with `@BotFather` and copy its bot token.
2. Open the bot in Telegram and press **Start**. For a group, add the bot to the group.
3. Obtain the destination chat ID (for a private chat, use a trusted Telegram getUpdates/chat-ID method after sending the bot a message; for a group, use that group's chat ID).
4. In GitHub, open **RZP-99 → Settings → Secrets and variables → Actions → New repository secret**.
5. Add these two repository secrets exactly:
   - `TELEGRAM_BOT_TOKEN` = the bot token
   - `TELEGRAM_CHAT_ID` = the destination chat ID
6. Open **Actions → RZP-99 Telegram Connection Test → Run workflow**. A successful run sends a test message to Telegram.

The live scanner then sends detected signals to that chat on its 15-minute schedule. Never commit the token or paste it into source files. If either secret is missing, the scanner logs that Telegram delivery is not configured.