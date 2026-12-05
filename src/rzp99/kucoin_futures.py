"""Public KuCoin Futures OHLCV downloader; market data only, no authentication."""
from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

from .market import Candle

BASE_URL = "https://api-futures.kucoin.com/api/v1/kline/query"
MAX_CANDLES_PER_REQUEST = 500
SUPPORTED_GRANULARITIES = {1, 5, 15, 30, 60, 120, 240, 480, 720, 1440, 10080}


def _to_epoch_ms(value: datetime) -> int:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("start/end timestamps must include a timezone")
    return int(value.timestamp() * 1000)


def fetch_kucoin_futures_klines(
    symbol: str,
    granularity: int,
    start: datetime,
    end: datetime,
    *,
    timeout: float = 15.0,
) -> list[Candle]:
    """Fetch inclusive UTC time range, paging in <=500-candle windows.

    KuCoin may omit intervals with no trades. Such gaps are preserved; no
    synthetic candles are inserted. The currently forming candle is not
    removed automatically, so callers should use a completed end boundary.
    """
    if not symbol or any(ch.isspace() for ch in symbol):
        raise ValueError("symbol must be a non-empty exchange symbol")
    if granularity not in SUPPORTED_GRANULARITIES:
        raise ValueError("unsupported KuCoin Futures granularity in minutes")
    start_ms, end_ms = _to_epoch_ms(start), _to_epoch_ms(end)
    if start_ms >= end_ms:
        raise ValueError("start must be earlier than end")
    if timeout <= 0:
        raise ValueError("timeout must be positive")

    interval_ms = granularity * 60_000
    if start_ms % interval_ms or end_ms % interval_ms:
        raise ValueError("start and end must align to candle boundaries")
    cursor = start_ms
    candles_by_time: dict[int, Candle] = {}

    while cursor <= end_ms:
        page_end = min(
            end_ms,
            cursor + interval_ms * (MAX_CANDLES_PER_REQUEST - 1),
        )
        query = urlencode({
            "symbol": symbol,
            "granularity": granularity,
            "from": cursor,
            "to": page_end,
        })
        try:
            with urlopen(f"{BASE_URL}?{query}", timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"KuCoin Futures kline request failed: {exc}") from exc

        if not isinstance(payload, dict) or payload.get("code") != "200000":
            raise RuntimeError(f"KuCoin Futures returned an unsuccessful response: {payload!r}")
        rows = payload.get("data")
        if not isinstance(rows, list) or len(rows) > MAX_CANDLES_PER_REQUEST:
            raise RuntimeError("KuCoin Futures returned an invalid candle page")

        page_timestamps: list[int] = []
        for row in rows:
            if not isinstance(row, (list, tuple)) or len(row) < 6:
                raise RuntimeError("KuCoin Futures returned a malformed candle row")
            try:
                timestamp_ms = int(row[0])
                candle = Candle(
                    timestamp=datetime.fromtimestamp(timestamp_ms / 1000, tz=timezone.utc),
                    open=float(row[1]),
                    high=float(row[2]),
                    low=float(row[3]),
                    close=float(row[4]),
                    volume=float(row[5]),
                )
            except (TypeError, ValueError, OverflowError, OSError) as exc:
                raise RuntimeError(f"KuCoin Futures returned invalid candle data: {exc}") from exc

            if not cursor <= timestamp_ms <= page_end:
                raise RuntimeError("KuCoin Futures returned a candle outside the requested page")
            page_timestamps.append(timestamp_ms)
            previous = candles_by_time.get(timestamp_ms)
            if previous is not None and previous != candle:
                raise RuntimeError("KuCoin Futures returned conflicting duplicate candles")
            candles_by_time[timestamp_ms] = candle

        # Some deployments cap responses below the documented 500 rows.
        # Continue from the last returned candle inside the same time window
        # until it is exhausted; only advance past the window when empty or complete.
        if page_timestamps and max(page_timestamps) < page_end:
            cursor = max(page_timestamps) + interval_ms
        else:
            cursor = page_end + interval_ms

    return [candles_by_time[key] for key in sorted(candles_by_time)]


def write_ohlcv_csv(candles: list[Candle], output: str | Path) -> None:
    if not candles:
        raise ValueError("refusing to write an empty OHLCV dataset")
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("timestamp", "open", "high", "low", "close", "volume"))
        for candle in candles:
            writer.writerow((
                candle.timestamp.isoformat(),
                candle.open,
                candle.high,
                candle.low,
                candle.close,
                candle.volume,
            ))


def _parse_time(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("use ISO-8601, e.g. 2025-01-01T00:00:00Z") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise argparse.ArgumentTypeError("timestamp must include timezone, preferably Z")
    return parsed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download public KuCoin Futures candles.")
    parser.add_argument("--symbol", required=True, help="KuCoin Futures contract, e.g. XBTUSDTM")
    parser.add_argument("--granularity", required=True, type=int, choices=sorted(SUPPORTED_GRANULARITIES),
                        help="Candle interval in minutes")
    parser.add_argument("--start", required=True, type=_parse_time, help="Inclusive ISO-8601 start")
    parser.add_argument("--end", required=True, type=_parse_time, help="Inclusive ISO-8601 end")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    candles = fetch_kucoin_futures_klines(args.symbol, args.granularity, args.start, args.end)
    write_ohlcv_csv(candles, args.output)
    print(f"Saved {len(candles)} candles to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
