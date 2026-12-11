"""Read-only Kalshi Financials catalog and selected 15-minute contract snapshots."""

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal, InvalidOperation
import json
import re
from threading import Lock
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from live_data import parse_series_markets, timestamp
from market_streams import retry_after
from oracle_jsonl import utc_now

BASE = "https://external-api.kalshi.com/trade-api/v2/"
SERIES_ID = re.compile(r"KX[A-Z0-9]+15M\Z")
QUARTER = timedelta(minutes=15)


@dataclass(frozen=True)
class FinanceSeries:
    ticker: str
    title: str
    group: str
    sources: tuple[str, ...]


class FinanceFeed:
    """Shared REST rate-limit handling. Never surface a failed response as a live snapshot."""

    def __init__(self, fetch=urlopen, clock=time.monotonic):
        self.fetch = fetch
        self.clock = clock
        self.lock = Lock()
        self.retry_at = 0.

    def read(self, path, params, limit):
        with self.lock:
            if self.clock() < self.retry_at:
                return None, "Kalshi rate limit. Waiting for the retry window."
            request = Request(BASE + path + "?" + urlencode(params),
                              headers={"Accept": "application/json", "User-Agent": "AtlasOracle/1.0"})
            try:
                with self.fetch(request, timeout=7) as response:
                    body = response.read(limit + 1)
                if len(body) > limit:
                    return None, "Kalshi response exceeded the safe size limit."
                payload = json.loads(body)
                if not isinstance(payload, dict):
                    raise ValueError("Invalid response")
                return payload, ""
            except HTTPError as exc:
                if exc.code == 429:
                    self.retry_at = self.clock() + max(15, retry_after(
                        exc.headers.get("Retry-After") if exc.headers else None
                    ))
                    return None, "Kalshi rate limit. Waiting for the retry window."
                return None, f"Kalshi returned HTTP {exc.code}."
            except (URLError, OSError, ValueError):
                return None, "Kalshi finance data is temporarily unavailable."

    def catalog(self):
        raw, error = self.read("series", {"category": "Financials"}, 8_000_000)
        if error:
            return [], error
        rows = raw.get("series")
        if not isinstance(rows, list):
            return [], "Kalshi returned an invalid Financials catalog."
        result = []
        for item in rows:
            if not isinstance(item, dict):
                continue
            ticker = item.get("ticker")
            if (item.get("category") != "Financials" or item.get("frequency") != "fifteen_min"
                    or not isinstance(ticker, str) or not SERIES_ID.fullmatch(ticker)):
                continue
            sources = tuple(str(source["name"])[:100] for source in (item.get("settlement_sources") or [])
                            if isinstance(source, dict) and source.get("name"))
            tags = item.get("tags") or []
            group = ("FX" if "Foreign Exchange" in tags else
                     "Treasury yields" if "Interest Rates" in tags else "Indexes and other financials")
            result.append(FinanceSeries(ticker, str(item.get("title") or ticker)[:120], group, sources))
        return sorted({row.ticker: row for row in result}.values(), key=lambda row: (row.group, row.title)), ""

    def snapshot(self, series):
        if not SERIES_ID.fullmatch(series.ticker):
            raise ValueError("Unsupported finance series identifier")
        cursor = None
        for _ in range(2):
            params = {"series_ticker": series.ticker, "status": "open", "limit": 100}
            if cursor:
                params["cursor"] = cursor
            raw, error = self.read("markets", params, 2_000_000)
            if error:
                return [], error
            if not isinstance(raw.get("markets"), list):
                return [], "Kalshi returned invalid contract data."
            rows = parse_series_markets(raw, series.ticker, utc_now())
            matches = [row for row in rows if timestamp(row["close"]) - timestamp(row["open"]) == QUARTER]
            if matches:
                return matches, ""
            following = raw.get("cursor")
            if not isinstance(following, str) or not following or following == cursor:
                break
            cursor = following
        return [], ""

    def recent_results(self, series):
        if not SERIES_ID.fullmatch(series.ticker):
            raise ValueError("Unsupported finance series identifier")
        raw, error = self.read("markets", {"series_ticker": series.ticker, "status": "settled", "limit": 12}, 500_000)
        if error:
            return [], error
        if not isinstance(raw.get("markets"), list):
            return [], "Kalshi returned invalid settlement data."
        return settlements(raw["markets"], series.ticker, utc_now()), ""


def settlements(rows, prefix, now):
    """Accept official outcomes only. Do not infer an outcome from a price or rule."""
    verified = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        ticker, status, result = row.get("ticker"), row.get("status"), row.get("result")
        opened, closed, at = map(timestamp, (row.get("open_time"), row.get("close_time"), row.get("settlement_ts")))
        if (not isinstance(ticker, str) or not ticker.startswith(prefix + "-")
                or status not in ("finalized", "settled") or result not in ("yes", "no")
                or not opened or not closed or closed - opened != QUARTER or not at or not closed <= at <= now):
            continue
        try:
            payout = Decimal(str(row.get("settlement_value_dollars")))
        except InvalidOperation:
            continue
        if not payout.is_finite() or payout != int(result == "yes"):
            continue
        verified.append({"Contract": ticker, "Outcome": result.upper(), "Closed UTC": closed,
                         "Finalized UTC": at, "Official value": row.get("expiration_value") or "Unavailable"})
    return sorted(verified, key=lambda row: row["Closed UTC"], reverse=True)


def quote_status(row, now):
    observed, close = timestamp(row.get("observed")), timestamp(row.get("close"))
    if close is not None and now >= close:
        return "Expired"
    if observed is None or now - observed > timedelta(seconds=30) or observed > now:
        return "Stale"
    return "REST snapshot"
