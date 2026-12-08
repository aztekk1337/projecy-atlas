"""Coinbase Exchange USD candles shared by the Oracle chart and model."""

from dataclasses import dataclass
from email.utils import parsedate_to_datetime
import json
import threading
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import numpy as np
import pandas as pd

ASSETS = ("BTC", "ETH", "SOL", "XRP")
MINUTE = pd.Timedelta(minutes=1)
HISTORY = pd.Timedelta(days=2)
PAGE = 300 * MINUTE
STALE = 3 * MINUTE
COLUMNS = ["Low", "High", "Open", "Close", "Volume"]


def parse_candles(payload, start, end):
    """Validate Coinbase's [epoch, low, high, open, close, volume] rows."""
    if not isinstance(payload, list) or any(
        not isinstance(row, list) or len(row) != 6 for row in payload
    ):
        raise ValueError("Invalid candle response")
    raw = pd.DataFrame(payload, columns=["time", *COLUMNS]).apply(
        pd.to_numeric, errors="coerce"
    )
    price = raw[["Low", "High", "Open", "Close"]]
    valid = (
        np.isfinite(raw).all(axis=1)
        & raw.time.mod(60).eq(0)
        & price.gt(0).all(axis=1)
        & raw.Low.le(price.min(axis=1))
        & raw.High.ge(price.max(axis=1))
        & raw.Volume.ge(0)
    )
    raw = raw.loc[valid].copy()
    raw.index = pd.to_datetime(raw.pop("time"), unit="s", utc=True, errors="coerce")
    return raw.loc[(raw.index >= start) & (raw.index < end)].sort_index().loc[
        lambda frame: ~frame.index.duplicated(keep="last")
    ]


def fetch_page(asset, start, end):
    # The endpoint can include candles earlier than start. Parse and bound them.
    query = urlencode({"start": start.isoformat(), "end": (end - MINUTE).isoformat(),
                       "granularity": 60})
    url = f"https://api.exchange.coinbase.com/products/{asset}-USD/candles?{query}"
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "ProjectAtlas/2"})
    with urlopen(request, timeout=5) as response:
        payload = json.loads(response.read(512_000))
    return parse_candles(payload, start, end)


@dataclass(frozen=True)
class Snapshot:
    candles: pd.DataFrame
    observed: pd.Timestamp | None = None
    error: str = ""
    retry_at: pd.Timestamp | None = None

    def fresh(self, now):
        return not self.candles.empty and now - (self.candles.index[-1] + MINUTE) <= STALE


class StaleCandles(ValueError):
    pass


class CandleFeed:
    """One rolling snapshot per asset, with single-flight polling and backoff."""

    def __init__(self, fetch=fetch_page, clock=lambda: pd.Timestamp.now(tz="UTC")):
        self.fetch = fetch
        self.clock = clock
        self.lock = threading.Lock()
        self.asset_locks = {asset: threading.Lock() for asset in ASSETS}
        self.snapshots = {}
        self.failures = {}
        self.rate_limit_until = None

    def latest(self, asset):
        return self.snapshots.get(asset)

    def snapshot(self, asset):
        if asset not in ASSETS:
            raise ValueError("Unsupported Coinbase asset")
        with self.asset_locks[asset]:
            return self._refresh(asset)

    def _refresh(self, asset):
        now = self.clock()
        previous = self.snapshots.get(asset, Snapshot(pd.DataFrame(columns=COLUMNS)))
        if previous.retry_at is not None and now < previous.retry_at:
            return previous
        with self.lock:
            rate_limit = self.rate_limit_until
        if rate_limit is not None and now < rate_limit:
            return Snapshot(previous.candles, previous.observed, "HTTP 429", rate_limit)

        end = now.floor("min")
        oldest = end - HISTORY
        candles = previous.candles
        # Keep the prior snapshot available during partial backfill and outages.
        start = oldest
        if previous.observed is not None and not candles.empty:
            # Resume at the last successful refresh after a partial catch-up.
            last_success = min(previous.observed.floor("min"), candles.index[-1])
            start = max(oldest, last_success - 4 * MINUTE)
        try:
            # Fetch newest first so even a partial initial backfill shows real candles.
            stop = end
            while start < stop:
                page_start = max(start, stop - PAGE)
                incoming = self.fetch(asset, page_start, stop)
                if not incoming.empty:
                    candles = incoming if candles.empty else pd.concat([candles, incoming])
                    candles = candles.loc[~candles.index.duplicated(keep="last")].sort_index()
                stop = page_start
            if candles.empty or now - (candles.index[-1] + MINUTE) > STALE:
                raise StaleCandles()
        except (OSError, ValueError, TypeError) as exc:
            failures = self.failures.get(asset, 0) + 1
            self.failures[asset] = failures
            completed = self.clock()
            retry = completed + pd.Timedelta(seconds=min(300, 15 * 2 ** min(failures - 1, 5)))
            error = type(exc).__name__
            if isinstance(exc, StaleCandles):
                error = "No fresh completed candles"
            if isinstance(exc, HTTPError):
                error = f"HTTP {exc.code}"
                if exc.code == 429:
                    retry = max(retry, retry_after(exc.headers.get("Retry-After") if exc.headers else None, completed))
                    with self.lock:
                        if self.rate_limit_until is None or retry > self.rate_limit_until:
                            self.rate_limit_until = retry
            current = Snapshot(candles.loc[candles.index >= oldest] if not candles.empty else candles,
                               previous.observed, error, retry)
        else:
            self.failures[asset] = 0
            completed = self.clock()
            latest_close = candles.index[-1] + MINUTE
            next_close = latest_close + MINUTE
            # Once the minute closes, retry briefly if the completed candle has not appeared.
            retry = next_close if next_close > completed else completed + pd.Timedelta(seconds=2)
            current = Snapshot(candles.loc[candles.index >= oldest], completed, retry_at=retry)
        self.snapshots[asset] = current
        return current


def retry_after(value, now):
    try:
        return now + pd.Timedelta(seconds=max(0, int(value)))
    except (TypeError, ValueError, OverflowError):
        try:
            return pd.Timestamp(parsedate_to_datetime(value)).tz_convert("UTC")
        except (TypeError, ValueError, OverflowError):
            return now
