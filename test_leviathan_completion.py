from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from oracle_leviathan import exhaustion_warning, volume_profile
from oracle_leviathan_overlay import update_markers
from oracle_terminal import benchmark_chart


class LeviathanCompletionTests(TestCase):
    def test_profile_sums_executed_side_volumes(self):
        rows = [(0.41, 1, 5), (0.419, -1, 3), (0.5, -1, 2)]
        profile = volume_profile(rows, "Kalshi", .5)
        self.assertEqual(profile["total_volume"], 10)
        self.assertEqual(profile["total_bins"], 2)
        first = profile["bins"][0]
        self.assertAlmostEqual(first["low"], .41)
        self.assertAlmostEqual(first["high"], .42)
        self.assertEqual((first["positive"], first["negative"]), (5., 3.))
        self.assertIsNone(volume_profile([], "Kraken", 100))

    def test_exhaustion_requires_prior_flow_and_price_confirmation(self):
        self.assertEqual(exhaustion_warning(100, 70, .02, 40, -.10, -.001), "Possible buying exhaustion")
        self.assertEqual(exhaustion_warning(100, -70, -.02, 40, .10, .001), "Possible selling exhaustion")
        self.assertIsNone(exhaustion_warning(100, 70, -.02, 40, -.10, -.001))
        self.assertIsNone(exhaustion_warning(100, 70, .02, 40, -.10, .011))
        self.assertIsNone(exhaustion_warning(100, 70, .02, 80, -.10, -.001))

    def test_overlay_dedupes_and_only_annotates_matching_observed_bars(self):
        snapshot = {"source": 105.9, "relative_5s": 4, "divergence": True, "large": [
            {"id": "once", "source": 104.2, "receipt": 104.3, "side": 1},
            {"id": "future", "source": 105.2, "receipt": 108., "side": -1},
        ]}
        state = update_markers(None, snapshot, 106)
        second = update_markers(state, snapshot, 106.5)
        self.assertEqual(state["events"], second["events"])
        self.assertEqual(len(second["events"]), 3)
        terms = SimpleNamespace(index="BRTI", ticker="fixture", target=50000., precision=2)
        ticks = [{"source_ms": 104300, "received": 104.4, "price": 50001.}]
        with patch("oracle_terminal.chart_component") as chart:
            benchmark_chart(terms, ticks, second)
        markers = chart.call_args.kwargs["data"]["markers"]
        self.assertEqual(len(markers), 1)
        self.assertEqual(markers[0]["text"], "Large Kalshi YES print")
        self.assertEqual(update_markers(None, snapshot, 111)["events"], [])
