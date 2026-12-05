from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from rzp99.data import load_ohlcv_csv
from rzp99.market import Candle


def test_candle_rejects_non_finite_values():
    stamp = datetime(2025, 1, 1, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="finite"):
        Candle(stamp, 1, float("nan"), 1, 1, 10)


def test_candle_requires_timezone_aware_timestamp():
    with pytest.raises(ValueError, match="timezone"):
        Candle(datetime(2025, 1, 1), 1, 1, 1, 1, 10)


def test_csv_loader_parses_utc_and_preserves_rows(tmp_path: Path):
    path = tmp_path / "market.csv"
    path.write_text(
        "timestamp,open,high,low,close,volume\n"
        "2025-01-01T00:00:00Z,100,102,99,101,12.5\n"
        "2025-01-01T01:00:00+00:00,101,103,100,102,15\n",
        encoding="utf-8",
    )
    candles = load_ohlcv_csv(path)
    assert len(candles) == 2
    assert candles[0].timestamp.utcoffset() == timedelta(0)
    assert candles[1].close == 102


def test_csv_loader_rejects_out_of_order_timestamps(tmp_path: Path):
    path = tmp_path / "market.csv"
    path.write_text(
        "timestamp,open,high,low,close,volume\n"
        "2025-01-01T01:00:00Z,100,102,99,101,12\n"
        "2025-01-01T00:00:00Z,101,103,100,102,15\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="strictly increasing"):
        load_ohlcv_csv(path)


def test_csv_loader_rejects_naive_timestamp(tmp_path: Path):
    path = tmp_path / "market.csv"
    path.write_text(
        "timestamp,open,high,low,close,volume\n"
        "2025-01-01T00:00:00,100,102,99,101,12\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="timezone"):
        load_ohlcv_csv(path)
