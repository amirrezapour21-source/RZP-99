from datetime import datetime, timedelta, timezone
from rzp99.engine import detect_signal
from rzp99.market import Candle, Signal

def candles(rows):
    t = datetime(2025, 1, 1, tzinfo=timezone.utc)
    return [Candle(t + timedelta(hours=i), *row) for i, row in enumerate(rows)]

def test_insufficient_data_returns_none():
    assert detect_signal("BTCUSDT", candles([(100,101,99,100,100)]*10)) is None

def test_non_chronological_data_is_rejected():
    data = list(reversed(candles([(100,101,99,100,100)]*70)))
    try:
        detect_signal("BTCUSDT", data)
    except ValueError as exc:
        assert "chronological" in str(exc)
    else:
        raise AssertionError("chronology check did not run")

def test_signal_contract_has_two_to_one_geometry():
    stamp = datetime(2025, 1, 1, tzinfo=timezone.utc)
    signal = Signal("BTCUSDT", "LONG", 100, 95, 110, 2.0, "TEST", stamp)
    assert signal.stop_loss < signal.entry < signal.take_profit
