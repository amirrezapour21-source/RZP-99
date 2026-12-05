"""Conservative OHLCV backtest for candidate signals; not an execution simulator."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from .engine import detect_signal
from .market import Candle


@dataclass(frozen=True, slots=True)
class TradeResult:
    symbol: str
    side: str
    entry_time: datetime
    exit_time: datetime
    entry: float
    exit: float
    stop_loss: float
    take_profit: float
    exit_reason: str
    gross_r: float
    net_r: float


@dataclass(frozen=True, slots=True)
class BacktestResult:
    trades: tuple[TradeResult, ...]
    signals_skipped: int
    open_at_end: int = 0

    @property
    def trade_count(self) -> int:
        return len(self.trades)

    @property
    def win_rate(self) -> float:
        return sum(t.net_r > 0 for t in self.trades) / len(self.trades) if self.trades else 0.0

    @property
    def profit_factor(self) -> float:
        gains = sum(t.net_r for t in self.trades if t.net_r > 0)
        losses = -sum(t.net_r for t in self.trades if t.net_r < 0)
        if losses == 0:
            return float("inf") if gains > 0 else 0.0
        return gains / losses


def run_backtest(
    symbol: str,
    candles: Sequence[Candle],
    *,
    fee_bps_per_side: float = 5.0,
    slippage_bps_per_side: float = 2.0,
    max_holding_bars: int = 24,
    fast_ema: int = 20,
    slow_ema: int = 50,
    atr_period: int = 14,
    volume_period: int = 20,
    stop_atr_buffer: float = 0.25,
    target_rr: float = 2.0,
) -> BacktestResult:
    """Signal at close; enter next open; scan OHLC without intrabar path assumptions.

    Stop wins when stop and target are both touched in one candle. A stop gap
    fills at the worse opening price. Target gaps fill at the target limit.
    Incomplete positions at the end of available data are counted separately.
    Costs are a simplified proportional fee+slippage estimate on both sides.
    """
    if fee_bps_per_side < 0 or slippage_bps_per_side < 0 or max_holding_bars < 1:
        raise ValueError("costs must be non-negative and max_holding_bars positive")
    if any(candles[i].timestamp >= candles[i + 1].timestamp for i in range(len(candles) - 1)):
        raise ValueError("candles must be strictly chronological")

    trades: list[TradeResult] = []
    skipped = 0
    open_at_end = 0
    i = max(slow_ema, atr_period + 1, volume_period + 1)
    cost_rate = (fee_bps_per_side + slippage_bps_per_side) / 10000.0

    while i < len(candles) - 1:
        signal = detect_signal(
            symbol, candles[: i + 1], fast_ema=fast_ema, slow_ema=slow_ema,
            atr_period=atr_period, volume_period=volume_period,
            stop_atr_buffer=stop_atr_buffer, target_rr=target_rr,
        )
        if signal is None:
            i += 1
            continue

        entry_bar = i + 1
        entry = candles[entry_bar].open
        if signal.side == "LONG":
            risk = entry - signal.stop_loss
            valid_geometry = risk > 0 and signal.take_profit > entry
        else:
            risk = signal.stop_loss - entry
            valid_geometry = risk > 0 and signal.take_profit < entry
        if not valid_geometry:
            skipped += 1
            i += 1
            continue

        exit_index = None
        exit_price = None
        reason = None
        horizon_end = entry_bar + max_holding_bars - 1
        last_index = min(len(candles) - 1, horizon_end)

        for j in range(entry_bar, last_index + 1):
            bar = candles[j]
            if signal.side == "LONG":
                stop_hit = bar.low <= signal.stop_loss
                target_hit = bar.high >= signal.take_profit
                if stop_hit:
                    exit_index, exit_price, reason = j, min(bar.open, signal.stop_loss), "STOP"
                    break
                if target_hit:
                    exit_index, exit_price, reason = j, signal.take_profit, "TARGET"
                    break
            else:
                stop_hit = bar.high >= signal.stop_loss
                target_hit = bar.low <= signal.take_profit
                if stop_hit:
                    exit_index, exit_price, reason = j, max(bar.open, signal.stop_loss), "STOP"
                    break
                if target_hit:
                    exit_index, exit_price, reason = j, signal.take_profit, "TARGET"
                    break

        if exit_index is None:
            if horizon_end >= len(candles):
                open_at_end += 1
                i += 1
                continue
            exit_index, exit_price, reason = last_index, candles[last_index].close, "TIME"

        direction = 1.0 if signal.side == "LONG" else -1.0
        gross_r = direction * (exit_price - entry) / risk
        cost_r = cost_rate * (entry + exit_price) / risk
        net_r = gross_r - cost_r
        trades.append(TradeResult(
            symbol, signal.side, candles[entry_bar].timestamp,
            candles[exit_index].timestamp, entry, exit_price,
            signal.stop_loss, signal.take_profit, reason, gross_r, net_r,
        ))
        i = exit_index + 1

    return BacktestResult(tuple(trades), skipped, open_at_end)
