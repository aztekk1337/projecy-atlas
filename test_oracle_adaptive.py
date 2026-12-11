from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

import numpy as np

from oracle_adaptive_path import first_passage, path_diagnostics
from oracle_adaptive_report import report_for
from oracle_adaptive_stress import CLOSE, STRIKE, draw_errors, first_streak, forecast, generate
from oracle_quant_adapter import live_forecast


class AdaptiveTests(TestCase):
    def test_vectorized_gaussian_and_both_simulations_match_live_math(self):
        rng = np.random.default_rng(42)
        path = generate("random", rng, 1)
        close = datetime(2026, 12, 11, 12, 15, tzinfo=timezone.utc)

        terms = SimpleNamespace(target=STRIKE, precision=2, opened=close - timedelta(minutes=15), closes=close)
        for horizon in (900, 60, 30, 10):
            with self.subTest(horizon=horizon):
                at = CLOSE - horizon
                now = close - timedelta(seconds=horizon)
                ticks = [{"source_ms": int((now.timestamp() - at + i) * 1000),
                          "received": now.timestamp() - at + i, "price": path[0, i]}
                         for i in range(at - 90, at + 1)]
                if horizon < 60:
                    ticks[-1]["window"] = {
                        "window_size": 60 - horizon, "window_start_ts_ms": int(close.timestamp() - 60) * 1000,
                        "window_end_ts_exclusive": int(now.timestamp() * 1000),
                        "value": float(path[0, CLOSE - 59:at + 1].mean()),
                    }
                real = live_forecast(terms, ticks, now)
                values, _ = forecast(path, horizon, draw_errors(np.arange(max(1, horizon - 59), horizon + 1)))
                self.assertAlmostEqual(values[0, 0], real["probability_yes"], places=9)
                self.assertEqual(values[0, 1], real["simulation"]["probability_yes"])
                self.assertEqual(values[0, 2], real["simulation"]["gaussian_probability_yes"])

    def test_path_metrics_are_conditional_and_monotonic(self):
        self.assertEqual(first_passage(0, 1, 30), 1.)
        self.assertLess(first_passage(4, 1, 30), first_passage(4, 1, 60))
        with self.assertRaises(ValueError):
            first_passage(4, 0, 30)
        estimate = {"probability_yes": .5, "reference_price": 50001., "sigma_dollars_per_sqrt_second": 1.,
                    "mean": 50000., "sd": 2., "remaining": 30}
        report = path_diagnostics(SimpleNamespace(target=50000., precision=2), estimate)
        self.assertLess(report["shift_to_45_yes"], 0.)
        self.assertGreater(report["shift_to_55_yes"], 0.)
        self.assertGreater(report["distance_in_30s_sigma"], 0.)

    def test_transient_crossing_is_not_a_sustained_reversal(self):
        crossing = np.array([[False, True, False, True], [False, True, True, False]])
        np.testing.assert_array_equal(first_streak(crossing, 2), [-1, 1])

    def test_empty_real_archive_claims_zero(self):
        with TemporaryDirectory() as directory:
            report = report_for(Path(directory), "BTC", datetime(2026, 12, 11, tzinfo=timezone.utc))
        self.assertEqual(report["real_contracts"], 0)
        self.assertTrue(all(row["settled"] == 0 for row in report["settlement"].values()))
