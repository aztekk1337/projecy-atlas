from datetime import datetime, timedelta, timezone
import io
import json
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError

from oracle_finance import FinanceFeed, FinanceSeries, quote_status, settlements

NOW = datetime(2026, 12, 11, 13, 7, tzinfo=timezone.utc)
SERIES = FinanceSeries("KXEURUSD15M", "EUR/USD", "FX", ("Pyth",))


def market():
    return {"ticker": SERIES.ticker + "-FIXTURE", "open_time": (NOW - timedelta(minutes=7)).isoformat(),
            "close_time": (NOW + timedelta(minutes=8)).isoformat(), "status": "active",
            "yes_bid_dollars": ".42", "yes_ask_dollars": ".48", "no_bid_dollars": ".52", "no_ask_dollars": ".58",
            "floor_strike": 1.08234, "rules_primary": "Pyth point close",
            "rules_secondary": "Rounding to 5 decimal places."}


class FinanceTests(TestCase):
    def test_catalog_requires_financials_and_exact_series(self):
        row = {"ticker": SERIES.ticker, "category": "Financials", "frequency": "fifteen_min",
               "title": "EUR/USD", "tags": ["Foreign Exchange"], "settlement_sources": [{"name": "Pyth"}]}
        payload = {"series": [row, {**row, "ticker": "KXEURUSD15MTEST"},
                              {**row, "ticker": "KXBTC15M", "category": "Crypto"},
                              {**row, "ticker": "KXOTHER15M", "frequency": "daily"}]}
        rows, error = FinanceFeed(fetch=lambda *a, **k: io.BytesIO(json.dumps(payload).encode())).catalog()
        self.assertEqual(rows, [SERIES])
        self.assertEqual(error, "")

    def test_snapshot_enforces_actual_duration_and_classifies_age(self):
        payload = {"markets": [market(), {**market(), "ticker": SERIES.ticker + "-WRONG",
                                         "close_time": (NOW + timedelta(minutes=23)).isoformat()}]}
        feed = FinanceFeed(fetch=lambda *a, **k: io.BytesIO(json.dumps(payload).encode()))
        with patch("oracle_finance.utc_now", return_value=NOW):
            rows, error = feed.snapshot(SERIES)
        row, = rows
        self.assertEqual(error, "")
        self.assertEqual(row["rules"], "Pyth point close")
        self.assertAlmostEqual(row["mid"], .45)
        self.assertEqual(quote_status(row, NOW), "REST snapshot")
        self.assertEqual(quote_status(row, NOW + timedelta(seconds=31)), "Stale")
        self.assertEqual(quote_status(row, NOW + timedelta(minutes=8)), "Expired")

    def test_official_settlements_require_finalized_timestamp_and_payout(self):
        closed = NOW + timedelta(minutes=8)
        at = closed + timedelta(seconds=10)
        row = {**market(), "status": "finalized", "result": "yes", "settlement_ts": at.isoformat(),
               "settlement_value_dollars": "1.00"}
        correct, = settlements([row, {**row, "settlement_value_dollars": "0.00"},
                                {**row, "status": "open"}], SERIES.ticker, at)
        self.assertEqual(correct["Outcome"], "YES")
        self.assertEqual(settlements([row], SERIES.ticker, closed), [])

    def test_429_blocks_subsequent_requests(self):
        calls = []
        def fetch(*args, **kwargs):
            calls.append(args)
            raise HTTPError("fixture", 429, "slow down", {"Retry-After": "45"}, None)

        feed = FinanceFeed(fetch=fetch, clock=lambda: 1.)
        self.assertIn("rate limit", feed.snapshot(SERIES)[1])
        self.assertIn("rate limit", feed.catalog()[1])
        self.assertEqual(len(calls), 1)
        self.assertEqual(feed.retry_at, 46)
