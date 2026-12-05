# RZP-99

Independent cryptocurrency signal-generation bot.

## Initial scope
- Generate and publish trade signals; do not place live orders.
- Prefer clear, deterministic entry, stop-loss, take-profit, and invalidation rules.
- Avoid excessive filters and do not fabricate unavailable market data.
- Evaluate execution costs, liquidity, and signal timing before considering any strategy validated.

## Security
- Never commit API keys, bot tokens, passwords, or `.env` files.
- Use GitHub Actions Secrets for automation credentials.
- Keep `.env` local and excluded through `.gitignore`.

## Project status
Repository bootstrap only. Strategy specification, implementation, and tests are not yet complete.
