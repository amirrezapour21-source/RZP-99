from datetime import datetime, timedelta, timezone
import pytest
from rzp99.backtest import run_backtest
from rzp99.market import Candle

def make(rows):
    start=datetime(2025,1,1,tzinfo=timezone.utc)
    return [Candle(start+timedelta(hours=i),*r) for i,r in enumerate(rows)]

def test_empty_history_returns_no_trades():
    result=run_backtest("BTCUSDT",make([(100,101,99,100,100)]*10))
    assert result.trade_count == 0

def test_negative_costs_are_rejected():
    with pytest.raises(ValueError):
        run_backtest("BTCUSDT",make([(100,101,99,100,100)]*80),fee_bps_per_side=-1)

def test_result_metrics_are_defined_for_empty_result():
    result=run_backtest("BTCUSDT",make([(100,101,99,100,100)]*10))
    assert result.win_rate == 0.0
    assert result.profit_factor == 0.0
