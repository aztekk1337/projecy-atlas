from math import isfinite
from unittest import TestCase

from oracle_bocpd import BOCPD, combine


class BocpdTests(TestCase):
    def test_stable_series_keeps_low_changepoint_mass(self):
        detector = BOCPD(hazard=1 / 50, max_run=40)
        last = None
        for _ in range(30):
            last = detector.update(0.01)
        self.assertTrue(isfinite(last["changepoint_probability"]))
        self.assertLess(last["changepoint_probability"], .25)
        self.assertGreater(last["map_run_length"], 5)

    def test_mean_shift_raises_changepoint_probability(self):
        detector = BOCPD(hazard=1 / 40, max_run=50)
        for _ in range(25):
            detector.update(0.0)
        before = detector.snapshot()["changepoint_probability"]
        after = None
        for _ in range(3):
            after = detector.update(1.8)
        self.assertGreater(after["changepoint_probability"], before)
        self.assertGreaterEqual(after["run_length_collapse"], 0.)
        self.assertLessEqual(after["changepoint_probability"], 1.)

    def test_nonfinite_values_are_ignored(self):
        detector = BOCPD()
        detector.update(0.2)
        snapshot = detector.update(float("nan"))
        self.assertEqual(snapshot["n"], 1)

    def test_combine_is_bounded(self):
        left = BOCPD()
        right = BOCPD()
        for value in (0.1, 0.1, 1.5):
            left.update(value)
            right.update(-value)
        pooled = combine(left.snapshot(), right.snapshot())
        self.assertGreaterEqual(pooled["score"], 0.)
        self.assertLessEqual(pooled["score"], 1.)
