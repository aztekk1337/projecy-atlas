import unittest
from datetime import datetime, timedelta, timezone

from oracle_model_scorecard import matched_scorecard


class MatchedScorecardTest(unittest.TestCase):
    def test_correction_compares_same_finalized_contracts_and_forecast_times(self):
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        rows, outcomes, corrections = [], {}, {}
        for index in range(5):
            timestamp = start + timedelta(minutes=15 * index)
            close = timestamp + timedelta(minutes=5)
            ticker = str(index)
            rows.append({"ticker": ticker, "as_of": timestamp.isoformat(), "close": close.isoformat(),
                         "probability_yes": .5, "simulation": {"probability_yes": .7}})
            outcomes[ticker] = {"close": close.isoformat(), "settled_at": close.isoformat(),
                                "result": "yes", "source": "Kalshi finalized market REST"}
            if index < 2:
                corrections[ticker, timestamp] = .9
        outcomes["3"]["source"] = "Exchange proxy"
        rows[4]["as_of"] = rows[4]["close"]
        rows.append(rows[0].copy())

        uncorrected = matched_scorecard(rows, outcomes, start, min_contracts=2)
        self.assertEqual(uncorrected["student_t_vs_gaussian"]["n"], 3)
        matched = matched_scorecard(rows, outcomes, start, corrections, min_contracts=2)
        self.assertTrue(all(score["n"] == 2 for score in matched.values()))
        self.assertAlmostEqual(matched["correction_vs_student_t"]["candidate_brier"], .01)
        self.assertAlmostEqual(matched["correction_vs_student_t"]["baseline_brier"], .09)
