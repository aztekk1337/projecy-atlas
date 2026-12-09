from datetime import datetime, timezone
import math
from unittest import TestCase

from oracle_contract_data import official_terms
from oracle_factors import GROUPS, factor_snapshot
from oracle_quant_adapter import live_forecast
from test_oracle_contract import market


class FactorTests(TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 8, 12, 8, 2, tzinfo=timezone.utc)
        self.terms = official_terms("BTC", market(self.now))
        source = int(self.now.timestamp() * 1000) - 200
        self.ticks = [{"source_ms": source - i * 1000, "received": (source - i * 1000 + 75) / 1000,
                       "price": 50050 - i * .1} for i in reversed(range(302))]
        self.estimate = live_forecast(self.terms, self.ticks, self.now)

    def test_registry_and_point_in_time_measurements(self):
        names = [name for group in GROUPS.values() for name in group]
        self.assertEqual(len(set(names)), 64)
        values = factor_snapshot(self.terms, self.ticks, {}, self.estimate, self.now)["measured"]
        self.assertAlmostEqual(values["5-minute return"]["value"], math.log(50050 / 50020))
        self.assertEqual(values["RSI"]["value"], 100.)
        self.assertGreater(values["Probability sensitivity"]["value"], 0)
        self.assertEqual(values["Distance to target"]["role"], "Gaussian input")
        self.assertNotIn("Partial settlement average", values)
        self.assertNotIn("Kraken momentum", values)
        self.assertNotIn("Trade intensity", values)
        self.assertTrue(set(values) <= set(names))

    def test_books_are_ticker_and_receipt_gated(self):
        at = self.now.timestamp()
        quote = {"status": "Live", "contract": {"ticker": self.terms.ticker},
                 "research_book": {"source": at - 1., "received": at - .5, "imbalance": .2,
                                   "flow_as_of": at, "trade_age": .75, "trade_intensity_5s": 2.}}
        def measured():
            return factor_snapshot(self.terms, self.ticks, quote, self.estimate, self.now)["measured"]

        self.assertEqual(measured()["Trade intensity"]["age_seconds"], .75)
        self.assertAlmostEqual(measured()["Best imbalance"]["value"], .2)
        quote["research_book"]["received"] = at + 1
        self.assertNotIn("Best imbalance", measured())
        quote["research_book"]["received"] = at - .5
        quote["contract"]["ticker"] = "other"
        self.assertNotIn("Trade intensity", measured())
