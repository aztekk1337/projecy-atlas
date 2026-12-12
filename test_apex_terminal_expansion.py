from datetime import datetime, timezone
from unittest import TestCase

from oracle_leviathan import Trade
from oracle_live_intel import parse_announcements, parse_release_calendar
from oracle_microflow import VERSION, candles, features, research_vector, shock_events

NOW = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)


class TerminalExpansionTests(TestCase):
    def test_candles_require_observable_trades_and_keep_empty_separate(self):
        trades = [
            Trade("a", 110.1, 110.2, .4, 2, 1, .8),
            Trade("b", 110.5, 111.2, .52, 3, -1, 1.56),
            Trade("later", 110.8, 113., .9, 10, 1, 9),
        ]
        result = candles(trades, 112.5, "Kalshi", verified_empty=[111])
        self.assertEqual(len(result), 600)
        self.assertEqual(result[-3]["quality"], "missing")
        self.assertEqual(result[-1]["quality"], "empty")
        self.assertEqual(result[-1]["volume"], 0)
        row = result[-2]
        self.assertEqual((row["quality"], row["open"], row["close"], row["volume"]),
                         ("observed", .4, .48, 5.))
        self.assertEqual(features(result), {})

    def test_micro_features_and_shocks_are_derived_from_fresh_observations(self):
        bars = [{"quality": "observed", "open": 100, "close": 101, "high": 102, "low": 99, "volume": 8}
                for _ in range(8)]
        bars.append({"quality": "observed", "open": 100, "close": 100.5, "high": 104, "low": 99, "volume": 12})
        micro = {"source": 100., "version": VERSION, "features": features(bars)}
        self.assertEqual(micro["features"]["structure"], "Possible bull trap")
        self.assertEqual(micro["features"]["wick"], "Upper-wick rejection")
        self.assertEqual(len(research_vector({"microflow": micro}, 101)), 3)
        self.assertIsNone(research_vector({"microflow": micro}, 104))
        tape = {"source": 100., "price_change_5s": -.2, "relative_5s": 3., "large_count": 2,
                "liquidity": {"depth_fraction_change": -.4}}
        labels = [event["label"] for event in shock_events({"leviathan": tape}, micro, 101)]
        self.assertIn("Kalshi sell-off", labels)
        self.assertIn("Displayed liquidity depletion", labels)
        self.assertFalse(shock_events({"leviathan": tape}, micro, 104))

    def test_intel_rejects_future_publication_and_converts_official_schedule(self):
        content = b"""<rss><channel>
        <item><title>Digital asset release</title><pubDate>Sat, 12 Dec 2026 11:00:00 GMT</pubDate></item>
        <item><title>Future</title><pubDate>Sat, 12 Dec 2026 16:00:00 GMT</pubDate></item>
        </channel></rss>"""
        first, = parse_announcements("SEC", content, NOW)
        self.assertEqual(first["category"], "Digital assets")
        calendar = b"BEGIN:VEVENT\r\nDTSTART;TZID=US-Eastern:20261215T083000\r\nSUMMARY:Consumer Price Index\r\nEND:VEVENT"
        release, = parse_release_calendar(calendar, NOW)
        self.assertEqual(release["scheduled_utc"], "2026-12-15T13:30:00+00:00")
