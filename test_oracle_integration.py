import json
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import numpy as np
import pandas as pd
from streamlit.testing.v1 import AppTest

from oracle_backtest import analyze, features, training_samples, walk_forward
from oracle_chart import chart_payload
from oracle_feed import CandleFeed, HISTORY, MINUTE, Snapshot, parse_candles
from test_app import sample_quote


def candles(end):
    index = pd.date_range(end - HISTORY, end - MINUTE, freq="min")
    ticks = np.arange(len(index))
    close = 100 + ticks / 3000 + np.sin(ticks / 11) + 0.2 * np.sin(ticks / 3)
    return pd.DataFrame({"Open": close - .03, "High": close + .1, "Low": close - .1,
                         "Close": close, "Volume": 10 + np.cos(ticks / 17)}, index=index)


class CoinbaseFeedTests(unittest.TestCase):
    def setUp(self):
        self.now = pd.Timestamp("2026-12-01T13:00:00Z")
        self.frame = pd.concat([candles(self.now), candles(self.now + 5 * MINUTE).loc[self.now:]])
        self.fetch = Mock(side_effect=self.page)
        self.feed = CandleFeed(fetch=self.fetch, clock=lambda: self.now)

    def page(self, asset, start, end):
        return self.frame.loc[(self.frame.index >= start) & (self.frame.index < end)]

    def test_parse_ohlcv_bounds_duplicates_and_invalid_rows(self):
        t = int((self.now - MINUTE).timestamp())
        payload = [
            [t, 5, 10, 6, 7, 1], [t, 5, 10, 6, 8, 2],
            [t - 60, 5, 10, 20, 7, 1], [t - 120, 5, float("inf"), 6, 7, 1],
            [t + 60, 5, 10, 6, 7, 1],
        ]
        frame = parse_candles(payload, self.now - 5 * MINUTE, self.now)
        self.assertEqual(len(frame), 1)
        self.assertEqual(frame.index[0], self.now - MINUTE)
        self.assertEqual(frame.Close.iloc[0], 8)
        with self.assertRaises(ValueError):
            parse_candles({}, self.now - MINUTE, self.now)

    def test_refresh_at_candle_boundary_and_retry_publication_delay(self):
        self.now += pd.Timedelta(seconds=55)
        initial = self.feed.snapshot("BTC")
        self.assertEqual(initial.retry_at, self.now.floor("min") + MINUTE)
        self.now += pd.Timedelta(seconds=4)
        self.assertIs(self.feed.snapshot("BTC"), initial)
        self.now += pd.Timedelta(seconds=1)
        self.fetch.side_effect = lambda asset, start, end: self.page(asset, start, end).iloc[:-1]
        waiting = self.feed.snapshot("BTC")
        self.assertEqual(waiting.retry_at, self.now + pd.Timedelta(seconds=2))
        self.now += pd.Timedelta(seconds=2)
        self.fetch.side_effect = self.page
        closed = self.feed.snapshot("BTC")
        self.assertEqual(closed.candles.index[-1] + MINUTE, self.now.floor("min"))

    def test_rate_limited_then_reconnects_without_losing_chart(self):
        first = self.feed.snapshot("BTC")
        self.assertTrue(first.fresh(self.now))
        self.assertEqual(first.candles.index[-1], self.now - MINUTE)
        self.assertEqual(self.fetch.call_count, 10)
        self.assertIs(self.feed.snapshot("BTC"), first)
        self.now += MINUTE
        self.fetch.side_effect = HTTPError("https://example.com", 429, "", {"Retry-After": "90"}, None)
        failed = self.feed.snapshot("BTC")
        self.assertEqual(failed.error, "HTTP 429")
        self.assertEqual(failed.retry_at, self.now + pd.Timedelta(seconds=90))
        pd.testing.assert_frame_equal(failed.candles, first.candles.iloc[1:])
        self.assertEqual(self.feed.snapshot("ETH").error, "HTTP 429")
        self.assertEqual(self.fetch.call_count, 11)
        self.now += 2 * MINUTE
        self.fetch.side_effect = self.page
        restored = self.feed.snapshot("BTC")
        self.assertFalse(restored.error)
        self.assertEqual(restored.candles.index[-1], self.now - MINUTE)
        self.assertTrue(restored.candles.index.is_unique)
        self.assertEqual(len(restored.candles), len(first.candles))


class OracleIntegrationTests(unittest.TestCase):
    def test_walk_forward_has_no_future_label_leakage(self):
        now = pd.Timestamp("2026-12-01T13:00:00Z")
        frame = candles(now)
        samples = training_samples(features(frame, now))
        first_test = 100
        original = walk_forward(samples, first_test, first_test + 1)
        changed = samples.copy()
        changed.loc[changed.index >= samples.index[first_test], "outcome"] ^= 1
        pd.testing.assert_frame_equal(original, walk_forward(changed, first_test, first_test + 1))
        frame = frame.drop(frame.index[-23])
        self.assertIsNone(analyze(frame, now)[0])

    def test_chart_marker_and_backtest_use_same_closed_candle(self):
        now = pd.Timestamp("2026-12-01T13:00:00Z")
        frame = candles(now)
        model, report, error = analyze(frame, now)
        self.assertEqual(error, "")
        payload = chart_payload(frame, model)
        self.assertEqual(payload["bars"][-1]["close"], model["reference"])
        self.assertEqual(payload["marker"]["time"], payload["bars"][-1]["time"])
        self.assertIn(f"{model['p_up']:.1%}", payload["marker"]["text"])
        self.assertEqual(pd.Timestamp(model["target"]) - pd.Timestamp(model["at"]), 15 * MINUTE)
        observed = report["observations"]
        self.assertEqual(len(observed), report["holdout"])
        self.assertTrue(observed["forecast UTC"].diff().dropna().ge(15 * MINUTE).all())
        stale, report, _ = analyze(frame, now + 4 * MINUTE)
        self.assertIsNone(stale)
        self.assertIsNotNone(report)
        self.assertIsNone(chart_payload(frame, stale)["marker"])

    def test_streamlit_live_oracle_and_outage(self):
        now = pd.Timestamp.now(tz="UTC").floor("min")
        snapshot = Snapshot(candles(now), now)
        feed = Mock()
        feed.snapshot.return_value = snapshot
        with patch.dict("os.environ", {"ATLAS_COINBASE_AUTHORIZED": "true",
                                       "ATLAS_KALSHI_AUTHORIZED": "false"}), \
             patch("market_data.quote", side_effect=sample_quote), \
             patch("live_ui.snapshot", return_value=(None, "offline")), \
             patch("urllib.request.urlopen", side_effect=OSError("offline")), \
             patch("oracle_prediction_ui.coinbase_feed", return_value=feed):
            app = AppTest.from_file("app.py", default_timeout=30).run()
            app.radio(key="atlas_module").set_value("ORACLE").run()
            self.assertFalse(list(app.exception), [e.message for e in app.exception])
            self.assertTrue(any(m.label == "Reference UP probability" and m.value.endswith("%")
                                for m in app.metric))
            html = app.get("iframe")[0].proto.srcdoc
            payload = json.loads(html.split("const payload = ", 1)[1].split(";\n", 1)[0])
            self.assertIsNotNone(payload["marker"])
            next(b for b in app.button if b.label == "Record this research forecast").click().run()
            self.assertEqual(len(app.session_state["oracle_prediction_log"]), 1)
            feed.snapshot.return_value = Snapshot(snapshot.candles, now, "HTTP 503", now + MINUTE)
            app.run()
            self.assertFalse(list(app.exception), [e.message for e in app.exception])
            self.assertTrue(any("Feed interrupted" in warning.value for warning in app.warning))
            self.assertTrue(any(m.label == "Reference UP probability" and m.value == "—"
                                for m in app.metric))
