from datetime import datetime, timedelta, timezone

import pytest

import rzp99.backtest as backtest
from rzp99.backtest import run_backtest
from rzp99.market import Candle, Signal


def make(rows):
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    return [Candle(start + timedelta(hours=i), *r) for i, r in enumerate(rows)]


def flat_history(size=60):
    return make([(100, 101, 99, 100, 100)] * size)


def fake_signal():
    stamp = datetime(2025, 1, 3, tzinfo=timezone.utc)
    return Signal("BTCUSDT", "LONG", 100, 95, 110, 2.0, "TEST", stamp)


def test_empty_history_returns_no_trades():
    result = run_backtest("BTCUSDT", make([(100, 101, 99, 100, 100)] * 10))
    assert result.trade_count == 0


def test_negative_costs_are_rejected():
    with pytest.raises(ValueError):
        run_backtest("BTCUSDT", flat_history(80), fee_bps_per_side=-1)


def test_result_metrics_are_defined_for_empty_result():
    result = run_backtest("BTCUSDT", make([(100, 101, 99, 100, 100)] * 10))
    assert result.win_rate == 0.0
    assert result.profit_factor == 0.0


def test_stop_gap_fills_at_worse_open(monkeypatch):
    data = flat_history(70)
    data[52] = Candle(data[52].timestamp, 100, 101, 99, 100, 100)
    data[53] = Candle(data[53].timestamp, 90, 92, 88, 91, 100)
    calls = iter([fake_signal(), None])
    monkeypatch.setattr(backtest, "detect_signal", lambda *a, **k: next(calls, None))
    result = run_backtest("BTCUSDT", data, fee_bps_per_side=0, slippage_bps_per_side=0)
    assert result.trade_count == 1
    assert result.trades[0].exit_reason == "STOP"
    assert result.trades[0].exit == 90
    assert result.trades[0].gross_r == -2


def test_stop_wins_when_stop_and_target_hit_same_bar(monkeypatch):
    data = flat_history(70)
    data[52] = Candle(data[52].timestamp, 100, 101, 99, 100, 100)
    data[53] = Candle(data[53].timestamp, 100, 111, 94, 100, 100)
    calls = iter([fake_signal(), None])
    monkeypatch.setattr(backtest, "detect_signal", lambda *a, **k: next(calls, None))
    result = run_backtest("BTCUSDT", data, fee_bps_per_side=0, slippage_bps_per_side=0)
    assert result.trades[0].exit_reason == "STOP"
    assert result.trades[0].exit == 95


def test_incomplete_position_is_counted_separately(monkeypatch):
    data = flat_history(54)
    calls = iter([fake_signal(), None])
    monkeypatch.setattr(backtest, "detect_signal", lambda *a, **k: next(calls, None))
    result = run_backtest("BTCUSDT", data, max_holding_bars=5)
    assert result.trade_count == 0
    assert result.open_at_end == 1
    assert result.signals_skipped == 0


def test_costs_reduce_net_r(monkeypatch):
    data = flat_history(70)
    data[53] = Candle(data[53].timestamp, 100, 111, 99, 110, 100)
    calls = iter([fake_signal(), None])
    monkeypatch.setattr(backtest, "detect_signal", lambda *a, **k: next(calls, None))
    result = run_backtest("BTCUSDT", data, fee_bps_per_side=5, slippage_bps_per_side=2)
    assert result.trade_count == 1
    assert result.trades[0].net_r < result.trades[0].gross_r
