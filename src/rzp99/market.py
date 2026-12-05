"""Validated market data structures used by the signal engine."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import isfinite


@dataclass(frozen=True, slots=True)
class Candle:
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float

    def __post_init__(self) -> None:
        if not isinstance(self.timestamp, datetime):
            raise TypeError("timestamp must be a datetime")
        if self.timestamp.tzinfo is None or self.timestamp.utcoffset() is None:
            raise ValueError("timestamp must include a timezone")
        values = (self.open, self.high, self.low, self.close, self.volume)
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in values):
            raise TypeError("OHLCV values must be numeric")
        if not all(isfinite(v) for v in values):
            raise ValueError("OHLCV values must be finite")
        if min(self.open, self.high, self.low, self.close) <= 0 or self.volume < 0:
            raise ValueError("Prices must be positive and volume non-negative")
        if self.high < max(self.open, self.close, self.low):
            raise ValueError("Candle high is inconsistent")
        if self.low > min(self.open, self.close, self.high):
            raise ValueError("Candle low is inconsistent")


@dataclass(frozen=True, slots=True)
class Signal:
    symbol: str
    side: str
    entry: float
    stop_loss: float
    take_profit: float
    risk_reward: float
    setup: str
    candle_time: datetime

    def __post_init__(self) -> None:
        if self.side not in {"LONG", "SHORT"}:
            raise ValueError("side must be LONG or SHORT")
        if min(self.entry, self.stop_loss, self.take_profit) <= 0 or self.risk_reward <= 0:
            raise ValueError("Signal prices and risk_reward must be positive")
