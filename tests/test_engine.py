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


def test_long_pullback_rejection_emits_valid_signal(monkeypatch):
    import rzp99.engine as engine

    data = candles([
        (100, 101, 99, 100, 100),
        (100, 102, 99, 101, 100),
        (105, 106, 104, 105, 100),
        (106, 110, 105, 108, 120),
    ])
    monkeypatch.setattr(engine, "ema", lambda values, period: 105.0 if period == 2 else 100.0)
    monkeypatch.setattr(engine, "atr", lambda history, period: 2.0)

    signal = detect_signal(
        "BTCUSDT", data, fast_ema=2, slow_ema=3, atr_period=1,
        volume_period=2,
    )

    assert signal is not None
    assert signal.side == "LONG"
    assert signal.entry == 108
    assert signal.stop_loss == 103.5
    assert signal.take_profit == 117.0
    assert signal.risk_reward == 2.0


def test_short_pullback_rejection_emits_valid_signal(monkeypatch):
    import rzp99.engine as engine

    data = candles([
        (100, 101, 99, 100, 100),
        (100, 102, 99, 101, 100),
        (95, 96, 94, 95, 100),
        (94, 95, 90, 92, 120),
    ])
    monkeypatch.setattr(engine, "ema", lambda values, period: 95.0 if period == 2 else 100.0)
    monkeypatch.setattr(engine, "atr", lambda history, period: 2.0)

    signal = detect_signal(
        "BTCUSDT", data, fast_ema=2, slow_ema=3, atr_period=1,
        volume_period=2,
    )

    assert signal is not None
    assert signal.side == "SHORT"
    assert signal.entry == 92
    assert signal.stop_loss == 96.5
    assert signal.take_profit == 83.0
    assert signal.risk_reward == 2.0
