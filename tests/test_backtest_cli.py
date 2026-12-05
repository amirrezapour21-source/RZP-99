import json
from datetime import datetime, timedelta, timezone

from rzp99.backtest import BacktestResult, TradeResult
from rzp99.backtest_cli import main


def test_cli_emits_reproducible_json_summary(tmp_path, capsys):
    path = tmp_path / "flat.csv"
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    rows = ["timestamp,open,high,low,close,volume"]
    for i in range(80):
        stamp = (start + timedelta(hours=i)).isoformat()
        rows.append(f"{stamp},100,101,99,100,100")
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")

    assert main([str(path), "--symbol", "BTCUSDT"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["symbol"] == "BTCUSDT"
    assert payload["bars"] == 80
    assert payload["trade_count"] == 0
    assert payload["cost_assumptions_bps_per_side"] == {
        "fee": 5.0,
        "slippage": 2.0,
    }
    assert "not live execution" in payload["warning"]


def test_cli_serializes_unbounded_profit_factor_as_valid_json(tmp_path, capsys, monkeypatch):
    import rzp99.backtest_cli as cli

    path = tmp_path / "flat.csv"
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    rows = ["timestamp,open,high,low,close,volume"]
    for i in range(60):
        stamp = (start + timedelta(hours=i)).isoformat()
        rows.append(f"{stamp},100,101,99,100,100")
    path.write_text("\\n".join(rows) + "\\n", encoding="utf-8")
    trade = TradeResult("BTCUSDT", "LONG", start, start + timedelta(hours=1),
                        100, 110, 95, 110, "TARGET", 2.0, 1.8)
    monkeypatch.setattr(cli, "run_backtest", lambda *args, **kwargs: BacktestResult((trade,), 0, 0))

    assert main([str(path), "--symbol", "BTCUSDT"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["profit_factor"] is None
    assert payload["profit_factor_status"] == "unbounded_no_losses"
