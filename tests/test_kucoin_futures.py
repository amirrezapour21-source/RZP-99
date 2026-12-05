import json
from datetime import datetime, timedelta, timezone
from io import BytesIO
from urllib.parse import parse_qs, urlparse

import pytest

import rzp99.kucoin_futures as kucoin
from rzp99.data import load_ohlcv_csv


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload).encode()


def test_fetch_maps_futures_rows_to_utc_candles(monkeypatch):
    stamp = datetime(2025, 1, 1, tzinfo=timezone.utc)
    timestamp_ms = int(stamp.timestamp() * 1000)
    seen = []

    def fake_urlopen(url, timeout):
        seen.append((url, timeout))
        params = parse_qs(urlparse(url).query)
        page_start = int(params["from"][0])
        page_end = int(params["to"][0])
        rows = [[timestamp_ms, "100", "103", "99", "102", "12.5", "1275"]] if page_start <= timestamp_ms <= page_end else []
        return FakeResponse({"code": "200000", "data": rows})

    monkeypatch.setattr(kucoin, "urlopen", fake_urlopen)
    candles = kucoin.fetch_kucoin_futures_klines(
        "XBTUSDTM", 60, stamp, stamp + timedelta(hours=1)
    )

    assert len(candles) == 1
    assert candles[0].open == 100
    assert candles[0].high == 103
    assert candles[0].low == 99
    assert candles[0].close == 102
    assert candles[0].volume == 12.5
    assert candles[0].timestamp.utcoffset() == timedelta(0)
    params = parse_qs(urlparse(seen[0][0]).query)
    assert params["symbol"] == ["XBTUSDTM"]
    assert params["granularity"] == ["60"]


def test_fetch_paginates_at_500_candles(monkeypatch):
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    start_ms = int(start.timestamp() * 1000)
    calls = []

    def fake_urlopen(url, timeout):
        params = parse_qs(urlparse(url).query)
        calls.append(params)
        page_start = int(params["from"][0])
        page_end = int(params["to"][0])
        rows = []
        for index in range(500):
            ts = page_start + index * 60_000
            if ts > page_end:
                break
            rows.append([ts, 100, 101, 99, 100, 10])
        return FakeResponse({"code": "200000", "data": rows})

    monkeypatch.setattr(kucoin, "urlopen", fake_urlopen)
    end = start + timedelta(minutes=500)
    candles = kucoin.fetch_kucoin_futures_klines("XBTUSDTM", 1, start, end)

    assert len(calls) == 2
    assert len(candles) == 501
    assert candles[0].timestamp == start
    assert candles[-1].timestamp == end
    assert int(calls[0]["to"][0]) == start_ms + 499 * 60_000


def test_fetch_rejects_bad_time_range_and_interval(monkeypatch):
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="earlier"):
        kucoin.fetch_kucoin_futures_klines("XBTUSDTM", 60, start, start)
    with pytest.raises(ValueError, match="granularity"):
        kucoin.fetch_kucoin_futures_klines("XBTUSDTM", 7, start, start + timedelta(hours=1))
    with pytest.raises(ValueError, match="align"):
        kucoin.fetch_kucoin_futures_klines("XBTUSDTM", 60, start + timedelta(minutes=1), start + timedelta(hours=1))


def test_downloaded_csv_round_trips_through_strict_loader(monkeypatch, tmp_path):
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    ts = int(start.timestamp() * 1000)

    def fake_urlopen(url, timeout):
        params = parse_qs(urlparse(url).query)
        page_start = int(params["from"][0])
        page_end = int(params["to"][0])
        rows = [[ts, 100, 102, 99, 101, 15]] if page_start <= ts <= page_end else []
        return FakeResponse({"code": "200000", "data": rows})

    monkeypatch.setattr(kucoin, "urlopen", fake_urlopen)
    candles = kucoin.fetch_kucoin_futures_klines(
        "XBTUSDTM", 60, start, start + timedelta(hours=1)
    )
    path = tmp_path / "kucoin.csv"
    kucoin.write_ohlcv_csv(candles, path)
    loaded = load_ohlcv_csv(path)
    assert loaded == candles


def test_fetch_continues_when_server_caps_page_at_200_rows(monkeypatch):
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    start_ms = int(start.timestamp() * 1000)
    calls = []

    def fake_urlopen(url, timeout):
        params = parse_qs(urlparse(url).query)
        calls.append(params)
        page_start = int(params["from"][0])
        page_end = int(params["to"][0])
        rows = []
        for index in range(200):
            ts = page_start + index * 60_000
            if ts > page_end:
                break
            rows.append([ts, 100, 101, 99, 100, 10])
        return FakeResponse({"code": "200000", "data": rows})

    monkeypatch.setattr(kucoin, "urlopen", fake_urlopen)
    end = start + timedelta(minutes=500)
    candles = kucoin.fetch_kucoin_futures_klines("XBTUSDTM", 1, start, end)

    assert len(calls) == 3
    assert len(candles) == 501
    assert candles[0].timestamp == start
    assert candles[-1].timestamp == end
    assert int(calls[0]["from"][0]) == start_ms
    assert int(calls[1]["from"][0]) == start_ms + 200 * 60_000
    assert int(calls[2]["from"][0]) == start_ms + 400 * 60_000
