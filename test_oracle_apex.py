from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import TestCase

from oracle_apex import collect
from oracle_apex_validation import evaluate

BASE = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)


class ApexTests(TestCase):
    def test_unvalidated_flow_cannot_alter_the_baseline(self):
        at = BASE.timestamp()
        terms = SimpleNamespace(ticker="fixture", closes=BASE + timedelta(minutes=5), index="BRTI",
                                target=50000., precision=2)
        quote = {"contract": {"ticker": "fixture"}, "leviathan": {
            "source": at - 1, "version": "leviathan-v1", "windows": {"5": {"imbalance": -.9, "intensity": 5}},
            "large_count": 2, "large_delta": -5}}
        estimate = {"source_ms": int((at - 1) * 1000), "received": at - .5, "probability_yes": .62}
        result = collect(terms, estimate, quote, BASE)
        self.assertEqual(result["independent_yes"], .62)
        self.assertEqual(result["independent_no"], .38)
        self.assertIsNone(result["market_informed_yes"])
        self.assertEqual(result["contributors"], ["Quant"])
        self.assertTrue(result["layers"]["Paradox"]["observations"]["flow_opposes_gaussian"])
        self.assertEqual(result["layers"]["Hydra"]["quality"], "Unavailable")
        stale = collect(terms, estimate, quote, BASE + timedelta(seconds=4))
        self.assertIsNone(stale["independent_yes"])
        self.assertEqual(stale["contributors"], [])
        future = collect(terms, {**estimate, "received": at + .1}, quote, BASE)
        self.assertIsNone(future["independent_yes"])

    def test_apex_holdout_stays_separate_and_compares_market_cohort(self):
        rows, outcomes = [], {}
        for i in range(39):
            start = BASE + timedelta(minutes=15 * i)
            close = start + timedelta(minutes=5)
            ticker = str(i)
            rows.append({"ticker": ticker, "as_of": start, "close": close, "probability_yes": .6 if i % 2 else .4,
                         "market_midpoint": .56 if i % 2 else .44,
                         "factors": {"version": "atlas-factors-v1", "measured": {
                             "Volatility regime": {"value": 1.4 if i % 3 else .7}}},
                         "leviathan": {"version": "leviathan-v1", "source": start.timestamp() - 1,
                                       "pressure": .3 if i % 2 else -.3}})
            outcomes[ticker] = {"close": close, "settled_at": close + timedelta(seconds=1),
                                "result": "yes" if i % 2 else "no", "source": "Kalshi finalized market REST"}
        from oracle_microflow import VERSION
        for row in rows:
            row["microflow"] = {"version": VERSION, "source": row["as_of"].timestamp() - 1,
                                "features": {"streak": 3, "body_acceleration": .01, "volume": 15.}}
        cutoff = BASE + timedelta(minutes=15 * 30)
        outcomes["29"]["settled_at"] = cutoff
        outcomes["38"]["source"] = "Unofficial"
        result = evaluate(rows, outcomes, cutoff, min_fit=12, min_calibration=6, min_holdout=6)
        self.assertEqual(result["status"], "research_only")
        self.assertEqual(result["fit"] + result["calibration"], 29)
        self.assertEqual(result["holdout"], 8)
        self.assertEqual(result["models"]["market_informed_residual"]["versus_midpoint"]["n"], 8)
        self.assertIn("micro_cohort_market_informed", result["models"])
        weights = result["models"]["reference_bayesian_mixture"]["weights"]
        self.assertAlmostEqual(sum(weights.values()), 1.)
        self.assertEqual(evaluate([], {}, cutoff)["status"], "insufficient_sample")
