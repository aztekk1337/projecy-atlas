from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import patch

import numpy as np

from oracle_prime import VERSION, attach_prime, chart_structure, index_bars, probability_motion
from oracle_prime_validation import MEMBERS, evaluate, fit_weights


class OraclePrimeTests(TestCase):
    def points(self):
        return [{"source_ms": i * 1000, "received": i + .01, "price": 99 + (i % 3) + (10 if i >= 20 else 0)}
                for i in range(25)]

    def test_completed_bars_detect_break_and_preserve_missing_data(self):
        points = self.points()
        bars = index_bars(points, 25, 5)
        result = chart_structure(bars, 5, 25)
        self.assertEqual(result["event"], "Close above prior resistance")
        self.assertEqual(result["resistance"], 101.)
        points[15]["received"] = 26
        self.assertIsNone(chart_structure(index_bars(points, 25, 5), 5, 25))
        self.assertEqual(len(index_bars(self.points(), 24.5, 5)), 4)

    def test_probability_derivatives_do_not_cross_an_outage(self):
        v, a = probability_motion([(1, .50), (2, .51), (3, .54)])
        self.assertAlmostEqual(v, .03)
        self.assertAlmostEqual(a, .02)
        self.assertIsNone(probability_motion([(1, .50), (5, .54)]))

    def test_shadow_error_preserves_forecast(self):
        base = {"probability_yes": .62}
        with patch("oracle_prime.prime_snapshot", side_effect=ValueError("fixture")):
            with self.assertLogs("oracle_prime", level="WARNING"):
                attach_prime(None, [], {}, base, None)
        self.assertEqual(base, {"probability_yes": .62})

    def test_duplicate_model_cannot_increase_weight_on_gaussian_equivalent(self):
        x = np.array([[.8, .8, .4], [.2, .2, .6]])
        np.testing.assert_allclose(fit_weights(x, np.array([1, 0])), [1, 0, 0])

    def test_fit_calibration_and_holdout_are_separated(self):
        start = datetime(2026, 12, 10, tzinfo=timezone.utc)
        rows, results = [], {}
        for i in range(36):
            at = start + timedelta(minutes=(i - 24) * 15)
            close = at + timedelta(minutes=5)
            ticker = str(i)
            values = [.72, .75, .73] if i % 2 else [.28, .25, .27]
            rows.append({"ticker": ticker, "as_of": at, "close": close, "prime": {
                "version": VERSION, "independent_models": dict(zip(MEMBERS, values))}})
            results[ticker] = {"source": "Kalshi finalized market REST", "close": close,
                               "settled_at": close + timedelta(seconds=1), "result": "yes" if i % 2 else "no"}
        results["23"]["settled_at"] = start
        report = evaluate(rows, results, start, min_fit=10, min_calibration=5, min_holdout=10)
        self.assertEqual(report["status"], "research_only")
        self.assertEqual(report["holdout"], 12)
        self.assertEqual(report["fit"] + report["calibration"], 23)
        self.assertAlmostEqual(sum(report["weights"].values()), 1)
