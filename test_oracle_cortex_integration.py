from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import TestCase

from oracle_cortex import phantom
from oracle_cortex_recall import examples_from
from oracle_cortex_validation import evaluate
from oracle_reversal import VERSION

CLOSE = datetime(2026, 12, 11, 12, 15, tzinfo=timezone.utc)


class CortexIntegrationTests(TestCase):
    def test_recall_bridge_requires_full_observable_window(self):
        anchor = CLOSE - timedelta(minutes=5)
        rows = []
        for i, p in enumerate([.65, .44, .43, .42, .41, .4]):
            stamp = anchor + timedelta(seconds=i)
            rows.append({"ticker": "fixture", "model_version": "v1", "asset": "BTC",
                         "radar_version": VERSION, "stamp": stamp.timestamp(),
                         "as_of": stamp + timedelta(milliseconds=200 + i * 20),
                         "close": CLOSE, "velocity": -.01, "probability_yes": p})
        result, = examples_from(rows)
        self.assertTrue(result.flipped)
        self.assertEqual(result.horizon, 5)
        self.assertGreater(result.label_available_at, result.observed_at + 5)
        self.assertFalse(list(examples_from(rows[:4] + rows[5:])))
        self.assertFalse(list(examples_from([*rows, rows[3]])))

    def test_scenario_touch_is_distinct_from_averaged_settlement(self):
        estimate = {"observed_count": 59, "observed_sum": 59 * 49000.,
                    "source_ms": int((CLOSE.timestamp() - 1) * 1000),
                    "reference_price": 50000., "sigma_dollars_per_sqrt_second": 1.}
        result = phantom(SimpleNamespace(closes=CLOSE, target=50000., precision=2), estimate, paths=64)
        self.assertEqual(len(result), 8)
        for row in result.values():
            self.assertEqual(row["grid_touch"], 1.)
            self.assertEqual(row["settlement_yes"], 0.)
            self.assertLess(row["p05"], row["p95"])

    def test_empty_recall_holdout_is_not_promotion(self):
        report = evaluate([], CLOSE.timestamp())
        self.assertEqual(len(report), 6)
        self.assertTrue(all(row["versus_prior_frequency"]["status"] == "insufficient_sample"
                            for row in report.values()))
