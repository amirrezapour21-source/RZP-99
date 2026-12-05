"""Command-line entry point for reproducible CSV-based candidate backtests."""
from __future__ import annotations

import argparse
import json
from math import isfinite
from dataclasses import asdict
from pathlib import Path

from .backtest import run_backtest
from .data import load_ohlcv_csv


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run a signal-only OHLCV backtest.")
    parser.add_argument("csv", type=Path, help="CSV with timestamp,open,high,low,close,volume")
    parser.add_argument("--symbol", required=True, help="Market symbol, e.g. BTCUSDT")
    parser.add_argument("--fee-bps", type=float, default=5.0, help="Fee per side in basis points")
    parser.add_argument("--slippage-bps", type=float, default=2.0, help="Slippage per side in basis points")
    parser.add_argument("--max-holding-bars", type=int, default=24)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    candles = load_ohlcv_csv(args.csv)
    result = run_backtest(
        args.symbol,
        candles,
        fee_bps_per_side=args.fee_bps,
        slippage_bps_per_side=args.slippage_bps,
        max_holding_bars=args.max_holding_bars,
    )
    profit_factor = result.profit_factor
    payload = {
        "symbol": args.symbol,
        "bars": len(candles),
        "first_timestamp": candles[0].timestamp.isoformat(),
        "last_timestamp": candles[-1].timestamp.isoformat(),
        "trade_count": result.trade_count,
        "signals_skipped": result.signals_skipped,
        "open_at_end": result.open_at_end,
        "win_rate": result.win_rate,
        "profit_factor": profit_factor if isfinite(profit_factor) else None,
        "profit_factor_status": "finite" if isfinite(profit_factor) else "unbounded_no_losses",
        "net_r_total": sum(trade.net_r for trade in result.trades),
        "trades": [
            {
                **asdict(trade),
                "entry_time": trade.entry_time.isoformat(),
                "exit_time": trade.exit_time.isoformat(),
            }
            for trade in result.trades
        ],
        "cost_assumptions_bps_per_side": {
            "fee": args.fee_bps,
            "slippage": args.slippage_bps,
        },
        "warning": "Research output only; costs are simplified and this is not live execution.",
    }
    print(json.dumps(payload, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
