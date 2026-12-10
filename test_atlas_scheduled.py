from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from atlas_scheduled import collect, estimates, fee, paper_balance, quote_at, read_book, VERSION
from oracle_contract_data import official_terms
from oracle_jsonl import Journal
from test_oracle_contract import market, ticks


class ScheduledTests(TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 10, 12, 7, tzinfo=timezone.utc)
        self.row = {**market(self.now), "observed": self.now.isoformat(), "yes_bid": .4,
                    "yes_ask": .45, "no_ask": .6, "yes_ask_size": 2}
        self.terms = official_terms("BTC", self.row)

    def discover(self, asset):
        return ([self.row] if asset == "BTC" else []), ""

    def test_official_fixed_point_book_orientation(self):
        payload = b'{"orderbook_fp":{"yes_dollars":[["0.40","2.00"]],"no_dollars":[["0.55","1.00"]]}}'
        book = read_book(self.terms.ticker, lambda *a, **k: BytesIO(payload))
        self.assertAlmostEqual(book["yes_ask"], .45)
        self.assertAlmostEqual(book["no_ask"], .60)
        self.assertAlmostEqual(book["snapshot_imbalance"], 1 / 3)

    def test_stale_quotes_and_unlicensed_output(self):
        stale, _ = quote_at(self.row, {}, self.terms, self.now + timedelta(seconds=4))
        self.assertFalse(stale)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            summary = collect(root, discover=self.discover, clock=lambda: self.now)
            self.assertEqual(summary["active_assets"], ["BTC"])
            self.assertEqual(summary["written"], 0)
            self.assertFalse((root / "predictions.jsonl").exists())

    def test_immutable_forecast_and_paper_settlement(self):
        stream = Mock()
        stream.reference_ticks.return_value = ticks(self.now)
        stream.view.return_value = {}
        done = self.terms.closes + timedelta(seconds=5)
        official = {**self.row, "target": str(self.terms.target), "settled_at": done,
                    "settlement_index": "50010", "result": "yes", "source": "Kalshi finalized market REST"}
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for expected in (1, 0):
                report = collect(root, True, stream, discover=self.discover, clock=lambda: self.now)
                self.assertEqual(report["written"], expected)
            prediction, = Journal(root / "predictions.jsonl").values()
            self.assertEqual(prediction["call"], "YES")
            self.assertAlmostEqual(prediction["probability_yes"] + prediction["probability_no"], 1.)
            trades = Journal(root / "simulated-trades.jsonl").values()
            self.assertEqual(len(trades), 1)
            result = collect(root, True, discover=self.discover, get_settlement=lambda _: official,
                             clock=lambda: done + timedelta(seconds=1))
            self.assertEqual(result["written"], 0)
            self.assertEqual(result["settled_contracts"], 1)
            self.assertEqual(result["paper"]["cash"], Decimal("100.53"))
            self.assertEqual(result["latest"][0]["official_result"], "yes")
            self.assertTrue(result["performance"])

    def test_rate_limit_stops_further_discovery(self):
        discover = Mock(return_value=([], "Kalshi feed unavailable: HTTP 429 (rate limited)"))
        with TemporaryDirectory() as directory:
            summary = collect(Path(directory), discover=discover, clock=lambda: self.now)
        self.assertEqual(summary["health"], "degraded")
        self.assertIsNone(summary["last_successful_scan"])
        discover.assert_called_once_with("BTC")

    def test_fee_and_empty_simulation(self):
        self.assertEqual(fee(Decimal(".45")), Decimal(".02"))
        self.assertEqual(paper_balance([], {})["cash"], Decimal("100"))

    def test_future_settlements_cannot_train_or_weight(self):
        history = [{"asset": "BTC", "model_version": VERSION, "as_of": self.now - timedelta(days=1),
                    "ticker": str(i), "probability_yes": .6, "methods": {"gaussian": .6},
                    "signals": {"momentum": i}} for i in range(100)]
        outcomes = {row["ticker"]: {"result": "yes" if i % 2 else "no", "settled_at": self.now}
                    for i, row in enumerate(history)}
        forecasts, stats = estimates({"momentum": 1.}, .6, .5, history, outcomes, "BTC", self.now)
        self.assertEqual(forecasts, {"gaussian": .6, "market_midpoint": .5})
        self.assertEqual(stats["paired_settled"], 0)
        for row in outcomes.values():
            row["settled_at"] = self.now - timedelta(seconds=1)
        forecasts, _ = estimates({"momentum": 1.}, .6, .5, history, outcomes, "BTC", self.now)
        self.assertIn("momentum", forecasts)
        self.assertNotIn("independent_ensemble", forecasts)
