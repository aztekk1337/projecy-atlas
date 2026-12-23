from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import TestCase

from oracle_factors import REGISTRY_VERSION
from oracle_multi_signal import VERSION, capture, evaluate


class MultiSignalTests(TestCase):
    def test_future_other_contract_and_stale_books_are_excluded(self):
        at = datetime(2026, 12, 9, tzinfo=timezone.utc)
        terms = SimpleNamespace(ticker="contract")
        book = {"source": at.timestamp() - 1, "received": at.timestamp(),
                "flow_as_of": at.timestamp() + 1, "observed_ofi_5s": 9.,
                "mid": .5, "spread": .1, "imbalance_5": 0., "weighted_mid": .5,
                "bid_depth_5": 2., "ask_depth_5": 2.}
        quote = {"status": "Live", "contract": {"ticker": "contract"}, "research_book": book}
        self.assertIsNone(capture(terms, quote, {}, at)["observed_ofi_5s"])
        self.assertIsNone(capture(terms, quote, {}, at - timedelta(seconds=1)))
        self.assertIsNone(capture(terms, quote, {}, at + timedelta(seconds=5)))
        self.assertIsNone(capture(SimpleNamespace(ticker="next"), quote, {}, at))

    def test_finalized_labels_and_purged_holdout(self):
        start = datetime(2026, 12, 9, tzinfo=timezone.utc)
        rows, outcomes = [], {}
        for i in range(14):
            at = start + timedelta(minutes=(i - 8) * 15)
            ticker = str(i)
            midpoint = .35 if i % 2 else .65
            signals = {"version": VERSION, "book_source": at.timestamp() - 1,
                       "book_received": at.timestamp(), "mid": midpoint, "spread": .02,
                       "imbalance_5": .1, "weighted_mid": midpoint, "bid_depth_5": 10.,
                       "ask_depth_5": 8., "reference_momentum": .001,
                       "observed_ofi_5s": None, "trade_intensity_5s": None,
                       "signed_trade_volume_5s": None}
            close = at + timedelta(minutes=5)
            rows.append({"as_of": at, "close": close, "ticker": ticker, "target": "50000",
                         "reference_price": 50001, "required_average": 50000, "probability_yes": midpoint,
                         "simulation": {"probability_yes": midpoint}, "sigma_dollars_per_sqrt_second": 2.,
                         "observed_count": 0, "multi_signal": signals})
            outcomes[ticker] = {"result": "no" if i % 2 else "yes", "close": close,
                                "settled_at": close + timedelta(seconds=30),
                                "source": "Kalshi finalized market REST"}
        outcomes["7"]["settled_at"] = start
        outcomes["13"]["source"] = "Coinbase"
        report = evaluate(rows, outcomes, start, min_train=5, min_test=4)
        self.assertEqual(report["training_contracts"], 7)
        self.assertEqual(report["holdout_contracts"], 5)
        self.assertEqual(report["status"], "evaluated_not_promoted")
        for scores in report["models"].values():
            self.assertEqual(scores["kalshi_book_midpoint"]["n"], 5)
        for row in rows[1:]:
            row["factors"] = {"version": REGISTRY_VERSION, "measured": {"RSI": {"value": 55.}}}
        study = evaluate(rows, outcomes, start, min_train=5, min_test=4, study_factors=True)
        self.assertEqual(study["training_contracts"], 6)
        self.assertEqual(study["holdout_contracts"], 5)
        self.assertIn("independent_reference_factors", study["models"])
        self.assertIn("market_informed_factors", study["models"])
        self.assertIn("independent_without_momentum", study["models"])
        self.assertIn("market_informed_prereversal_factors", study["models"])
        from oracle_leviathan import VERSION as LEVIATHAN_VERSION
        for row in rows[1:]:
            row["leviathan"] = {"version": LEVIATHAN_VERSION,
                                "source": row["as_of"].timestamp() - .5,
                                "pressure": .1, "large_count": 2, "depth_fraction_change": -.2}
        volume = evaluate(rows, outcomes, start, min_train=5, min_test=4, study_leviathan=True)
        self.assertEqual((volume["training_contracts"], volume["holdout_contracts"]), (6, 5))
        self.assertIn("leviathan_cortex_baseline", volume["models"])
        self.assertIn("leviathan_all", volume["models"])
