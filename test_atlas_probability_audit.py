"""Exercise the supplied audit against known synthetic scoring outcomes."""

from datetime import datetime, timedelta, timezone
from unittest import TestCase

from atlas_probability_audit import audit


class ProbabilityAuditTests(TestCase):
    def test_paired_metrics_and_intervals_use_matching_contracts(self):
        time = datetime(2026, 12, 8, tzinfo=timezone.utc)
        rows = []
        for i in range(24):
            close = time + timedelta(minutes=15 * i)
            rows.append({"ticker": f"KXBTC15M-FIXTURE-{i}", "asset": "BTC", "checkpoint_minutes": ".5",
                         "model_version": "fixture", "issued_at": (close - timedelta(seconds=30)).isoformat(),
                         "close_at": close.isoformat(), "settled_at": (close + timedelta(seconds=3)).isoformat(),
                         "probability_yes": ".8", "result": "yes", "market_midpoint": ".5",
                         "reference_price": "101", "target": "100"})
        output = audit([*rows, rows[-1]])
        self.assertEqual(output["accepted"], 24)
        self.assertEqual(output["excluded"], {"duplicate checkpoint": 1})
        group, = output["groups"]
        self.assertAlmostEqual(group["paired_brier_difference"], -.21)
        self.assertEqual(group["index_matched"]["accuracy"], 1)
        self.assertEqual(set(group["paired_brier_ci_95"]), {"contract", "time_block"})
