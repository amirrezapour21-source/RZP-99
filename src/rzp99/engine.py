"""Experimental close-confirmed pullback signal candidate; never places orders."""
from collections.abc import Sequence
from .indicators import atr, ema
from .market import Candle, Signal

def detect_signal(symbol: str, candles: Sequence[Candle], *, fast_ema: int = 20,
                  slow_ema: int = 50, atr_period: int = 14, volume_period: int = 20,
                  stop_atr_buffer: float = 0.25, target_rr: float = 2.0) -> Signal | None:
    """Return a candidate after trend-aligned pullback rejection; defaults are unvalidated."""
    if min(fast_ema, slow_ema, atr_period, volume_period) < 1:
        raise ValueError("indicator periods must be positive")
    if target_rr <= 0 or stop_atr_buffer < 0:
        raise ValueError("invalid risk parameters")
    minimum = max(slow_ema, atr_period + 1, volume_period + 1) + 1
    if len(candles) < minimum:
        return None
    if any(candles[i].timestamp >= candles[i+1].timestamp for i in range(len(candles)-1)):
        raise ValueError("candles must be strictly chronological")

    closed = candles[:-1]
    fast = ema([c.close for c in closed], fast_ema)
    slow = ema([c.close for c in closed], slow_ema)
    volatility = atr(closed, atr_period)
    if fast is None or slow is None or volatility is None or volatility <= 0:
        return None
    previous, current = candles[-2], candles[-1]
    avg_volume = sum(c.volume for c in candles[-(volume_period+1):-1]) / volume_period
    if avg_volume <= 0 or current.volume < avg_volume:
        return None

    if fast > slow and previous.low <= fast and current.close > fast and current.close > previous.high:
        entry = current.close
        stop = previous.low - stop_atr_buffer * volatility
        risk = entry - stop
        if risk <= 0:
            return None
        return Signal(symbol, "LONG", entry, stop, entry + target_rr*risk, target_rr,
                      "PULLBACK_REJECTION", current.timestamp)
    if fast < slow and previous.high >= fast and current.close < fast and current.close < previous.low:
        entry = current.close
        stop = previous.high + stop_atr_buffer * volatility
        risk = stop - entry
        if risk <= 0:
            return None
        return Signal(symbol, "SHORT", entry, stop, entry - target_rr*risk, target_rr,
                      "PULLBACK_REJECTION", current.timestamp)
    return None
