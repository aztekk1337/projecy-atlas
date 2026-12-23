from unittest import TestCase

from oracle_prereversal import (absorption_score, exhaustion_score, microflow_score,
                                pre_reversal_features)
from oracle_reversal import Radar


def flow_view(**overrides):
    view = {"version": "leviathan-v1", "source": 10., "relative_5s": 2.4,
            "price_change_5s": -0.0001, "windows": {"5": {"imbalance": .8, "delta": 120.}},
            "absorption": "Possible seller absorption", "exhaustion": None, "divergence": True}
    view.update(overrides)
    return view


class PreReversalTests(TestCase):
    def test_absorption_and_exhaustion_are_signed_and_bounded(self):
        self.assertLess(absorption_score(flow_view()), 0)
        self.assertGreater(absorption_score(flow_view(price_change_5s=.0001,
                                                      windows={"5": {"imbalance": -.8, "delta": -90.}},
                                                      absorption="Possible buyer absorption")), 0)
        self.assertLess(exhaustion_score(flow_view(exhaustion="Possible buying exhaustion")), 0)
        self.assertGreater(exhaustion_score(flow_view(exhaustion="Possible selling exhaustion")), 0)
        self.assertGreaterEqual(absorption_score(flow_view()), -1)
        self.assertLessEqual(absorption_score(flow_view()), 1)

    def test_microflow_exhaustion_and_upper_wick_are_bearish(self):
        snapshot = {"version": "microflow-v1", "source": 10.,
                    "features": {"exhaustion": True, "streak": 4, "wick": "Upper-wick rejection",
                                 "structure": "Possible bull trap", "body_acceleration": .01}}
        self.assertLess(microflow_score(snapshot, 10.5), 0)

    def test_early_warning_fires_before_probability_crosses_half(self):
        radar = Radar()
        quiet = radar.update("BTC-fixture", {"probability_yes": .70, "source_ms": 0}, 0)
        self.assertEqual(quiet["state"], "YES dominant")
        warned = radar.update("BTC-fixture", {
            "probability_yes": .62, "source_ms": 1000, "reference_price": 50000.,
            "leviathan": flow_view(source=1., exhaustion="Possible buying exhaustion",
                                   windows={"5": {"imbalance": .8, "delta": -40.}}),
            "microflow": {"version": "microflow-v1", "source": 1.,
                          "features": {"exhaustion": True, "streak": 5, "wick": "Upper-wick rejection",
                                       "body_acceleration": .02, "volume": 12.}},
        }, 1)
        self.assertEqual(warned["event"], "warning")
        self.assertGreaterEqual(warned["probability_yes"], .55)
        self.assertTrue(warned["pre_reversal"]["early_warning"])
        self.assertEqual(warned["dominant"], "YES")

    def test_baseline_path_without_flow_still_waits_for_crossing(self):
        radar = Radar()
        rows = [radar.update("BTC-fixture", {"probability_yes": p, "source_ms": i * 1000}, i)
                for i, p in enumerate([.7, .62, .48])]
        self.assertNotEqual(rows[1]["event"], "warning")
        self.assertEqual(rows[2]["event"], "warning")

    def test_features_require_a_dominant_side(self):
        features = pre_reversal_features({"leviathan": flow_view()}, None, 10.)
        self.assertEqual(features["score"], 0.)
        self.assertFalse(features["early_warning"])
