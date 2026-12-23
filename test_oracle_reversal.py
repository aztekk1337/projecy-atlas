from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from oracle_reversal import Radar, ReversalRecorder, VERSION
from oracle_reversal_evaluation import eligible, evaluate

BASE = datetime(2026, 12, 11, tzinfo=timezone.utc)


def sample(radar, probabilities, ticker="BTC-fixture", start=0):
    return [radar.update(ticker, {"probability_yes": p, "source_ms": (start + i) * 1000}, start + i)
            for i, p in enumerate(probabilities)]


class RadarTests(TestCase):
    def test_temporary_crossing_warns_and_cancels(self):
        rows = sample(Radar(), [.7, .62, .48, .44, .62])
        self.assertEqual(rows[0]["state"], "YES dominant")
        self.assertIn("weakening", rows[1]["state"])
        self.assertEqual(rows[2]["event"], "warning")
        self.assertEqual(rows[-1]["event"], "cancelled")
        self.assertEqual(rows[-1]["dominant"], "YES")

    def test_persistence_and_symmetric_boundary(self):
        rows = sample(Radar(), [.7, .45, .45, .45, .45, .55, .55, .55, .55])
        self.assertEqual(rows[4]["state"], "Confirmed forecast flip to NO")
        self.assertEqual(rows[4]["detection_seconds"], 3)
        self.assertEqual(rows[8]["state"], "Confirmed forecast flip to YES")
        self.assertEqual(sum(row["event"] == "confirmed" for row in rows), 2)

    def test_reset_and_repeated_source_tick(self):
        radar = Radar()
        sample(radar, [.65, .44, .43])
        for _ in range(4):
            self.assertIsNone(radar.update("BTC-fixture", {"probability_yes": .43, "source_ms": 2000}, 2)["event"])
        self.assertEqual(radar.update("BTC-fixture", {"probability_yes": .4, "source_ms": 2000}, 9)["state"],
                         "Insufficient evidence")
        self.assertEqual(sample(radar, [.7], "next", 10)[0]["state"], "YES dominant")
        self.assertIsNone(radar.last["velocity"])

    def test_constructing_recorder_does_not_create_or_publish_journals(self):
        with TemporaryDirectory() as directory:
            ReversalRecorder(directory)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_discord_events_are_deduplicated_within_cooldown(self):
        from atlas_discord import Publisher
        from oracle_jsonl import Journal

        with TemporaryDirectory() as directory:
            root = Path(directory)
            events = Journal(root / "events.jsonl", timestamp_field="as_of")
            for i in (0, 10):
                events.put(str(i), {"id": str(i), "asset": "BTC", "ticker": "fixture", "event": "warning",
                                   "as_of": BASE + timedelta(seconds=i), "previous_probability": .56,
                                   "probability_yes": .49, "state": "Potential YES-to-NO reversal",
                                   "measured": {}, "model_version": "fixture"})
            publisher = Publisher(root, Mock(), None, "https://discord.com/api/webhooks/123/fixture",
                                  reversal=events)
            publisher.publish_reversals(BASE + timedelta(seconds=20))
            publisher.publish_reversals(BASE + timedelta(seconds=21))
            row, = publisher.outbox.events.values()
            self.assertEqual(row["id"], "radar:0")

    def test_inline_summary_retains_recent_flip_and_clears_when_stale(self):
        from streamlit.testing.v1 import AppTest

        app = AppTest.from_string("""
from datetime import datetime, timezone
from types import SimpleNamespace
import streamlit as st
from oracle_reversal_ui import reversal_summary, update_reversal
terms = SimpleNamespace(ticker="fixture")
for second, p in enumerate([.7, .44, .44, .44, .44, .43]):
    now = datetime.fromtimestamp(second, timezone.utc)
    reading = update_reversal(terms, {"probability_yes": p, "source_ms": second * 1000}, now)
if st.session_state.get("fixture_stale"):
    now = datetime.fromtimestamp(10, timezone.utc)
    reading = update_reversal(terms, {}, now)
reversal_summary(reading, now)
""").run()
        self.assertFalse(list(app.exception))
        self.assertTrue(any("Confirmed forecast flip to NO" in badge.value for badge in app.markdown))
        self.assertEqual(len(app.session_state["oracle_reversal_timeline"]["events"]), 2)
        app.session_state["fixture_stale"] = True
        app.run()
        self.assertTrue(any("Insufficient evidence" in badge.value for badge in app.markdown))

    def test_labels_require_causal_coverage_and_never_cross_close(self):
        radar = Radar()
        probabilities = [.7, .58, .44, .44, .44, .44, .44, .44]
        raw = sample(radar, probabilities, start=int(BASE.timestamp()))
        rows = [{**row, "ticker": "fixture", "radar_version": VERSION, "as_of": BASE + timedelta(seconds=i),
                 "close": BASE + timedelta(seconds=20)} for i, row in enumerate(raw)]
        observation, = eligible(rows, 5)
        self.assertEqual(observation[3:], (1, 0, 4.0))
        self.assertFalse(list(eligible(rows[:6], 5)))
        self.assertFalse(list(eligible([{**row, "close": BASE + timedelta(seconds=5)} for row in rows], 5)))
        self.assertEqual(evaluate(rows, 5, BASE)["status"], "insufficient_sample")

    def test_calibration_uses_distinct_chronological_contracts(self):
        rows = []
        for contract in range(18):
            start = BASE + timedelta(minutes=15 * contract)
            prices = [.7, .58, .44, .44, .44, .44, .44, .44] if contract % 2 else [.7, .68, .67, .69, .7, .7, .7, .7]
            observed = sample(Radar(), prices, str(contract), int(start.timestamp()))
            rows.extend({**row, "ticker": str(contract), "radar_version": VERSION,
                         "as_of": start + timedelta(seconds=i), "close": start + timedelta(minutes=15)}
                        for i, row in enumerate(observed))
        report = evaluate(rows, 5, BASE + timedelta(minutes=15 * 12),
                          min_train=4, min_calibration=4, min_test=4)
        self.assertEqual((report["fit"], report["calibration"], report["holdout"]), (8, 4, 6))
        self.assertIn("motion_and_flow", report["methods"])
        self.assertIn("simple_crossing", report["methods"])
        self.assertIn("pre_reversal_warning", report["methods"])
        self.assertIn("brier", report["methods"]["simple_crossing"])
        self.assertIn("log_loss", report["methods"]["simple_crossing"])
        self.assertIn("false_positive_rate", report["methods"]["simple_crossing"])
        study = evaluate(rows, 5, BASE + timedelta(minutes=15 * 12),
                         min_train=4, min_calibration=4, min_test=4, study_prereversal=True)
        self.assertIn("motion_flow_and_prereversal", study["methods"])
