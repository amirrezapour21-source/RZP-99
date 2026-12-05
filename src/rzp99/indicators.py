"""Deterministic EMA and ATR indicators."""
from collections.abc import Sequence
from .market import Candle

def ema(values: Sequence[float], period: int) -> float | None:
    if period < 1:
        raise ValueError("period must be >= 1")
    if len(values) < period:
        return None
    alpha = 2.0 / (period + 1.0)
    result = sum(values[:period]) / period
    for value in values[period:]:
        result = alpha * value + (1.0 - alpha) * result
    return result

def atr(candles: Sequence[Candle], period: int) -> float | None:
    if period < 1:
        raise ValueError("period must be >= 1")
    if len(candles) < period + 1:
        return None
    ranges = []
    for prev, cur in zip(candles, candles[1:]):
        ranges.append(max(cur.high-cur.low, abs(cur.high-prev.close), abs(cur.low-prev.close)))
    return sum(ranges[-period:]) / period
