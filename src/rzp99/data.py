"""Strict, exchange-agnostic OHLCV CSV ingestion for reproducible backtests."""
from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from .market import Candle

_REQUIRED = ("timestamp", "open", "high", "low", "close", "volume")


def load_ohlcv_csv(path: str | Path) -> list[Candle]:
    """Load ISO-8601 timezone-aware OHLCV rows without silently sorting or filling gaps.

    Required headers: timestamp,open,high,low,close,volume.
    Timestamps must be strictly increasing. Missing intervals are preserved as
    gaps because exchange candle feeds may omit intervals with no trades.
    """
    candles: list[Candle] = []
    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError("CSV is empty or missing a header")
        if tuple(name.strip() for name in reader.fieldnames) != _REQUIRED:
            raise ValueError(f"CSV headers must be exactly: {','.join(_REQUIRED)}")

        for row_number, row in enumerate(reader, start=2):
            try:
                raw_timestamp = (row["timestamp"] or "").strip()
                if not raw_timestamp:
                    raise ValueError("timestamp is blank")
                timestamp = datetime.fromisoformat(raw_timestamp.replace("Z", "+00:00"))
                values = {
                    name: float((row[name] or "").strip())
                    for name in _REQUIRED[1:]
                }
                candle = Candle(timestamp=timestamp, **values)
            except (TypeError, ValueError, KeyError) as exc:
                raise ValueError(f"invalid OHLCV row {row_number}: {exc}") from exc

            if candles and candle.timestamp <= candles[-1].timestamp:
                raise ValueError(
                    f"timestamps must be strictly increasing (row {row_number})"
                )
            candles.append(candle)

    if not candles:
        raise ValueError("CSV contains no OHLCV data rows")
    return candles
