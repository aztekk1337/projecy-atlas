import os
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import numpy as np
import pandas as pd
from streamlit.testing.v1 import AppTest

from oracle_backtest import analyze, features, training_samples, walk_forward
from oracle_chart import chart_payload
from oracle_feed import CandleFeed, HISTORY, MINUTE, Snapshot, parse_candles
from oracle_log import ForecastLog
from oracle_collector import collect, resolve_due
from oracle_jsonl import JsonlForecastLog
from oracle_performance import calibration, comparison, performance_frame
import psycopg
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

    def test_database_free_forecast_is_visible_and_unrecorded(self):
        now = pd.Timestamp.now(tz="UTC").floor("min")
        feed = Mock()
        feed.latest.return_value = Snapshot(candles(now), now)
        with patch.dict("os.environ", {"ATLAS_COINBASE_AUTHORIZED": "true",
                                       "ATLAS_ORACLE_DATABASE_URL": "",
                                       "ATLAS_KALSHI_AUTHORIZED": "false"}), \
             patch("market_data.quote", side_effect=sample_quote), \
             patch("live_ui.snapshot", return_value=(None, "offline")), \
             patch("urllib.request.urlopen", side_effect=OSError("offline")), \
             patch("oracle_prediction_ui.coinbase_feed", return_value=feed), \
             patch("oracle_prediction_ui.start_sampler"), \
             patch("oracle_prediction_ui.exchange_quote", return_value={
                 "status": "Live", "price": 100., "event": None}), \
             patch("oracle_prediction_ui.prediction_log") as ledger, \
             patch("oracle_prediction_ui.start_collector") as collector, \
             patch("oracle_prediction_ui.live_chart") as chart:
            app = AppTest.from_string("from oracle_ui import oracle_panel\noracle_panel()", default_timeout=30).run()
            app.radio(key="oracle_forecast_mode").set_value("Coinbase direction research").run()
            self.assertFalse(list(app.exception))
            self.assertTrue(any("Preview only" in item.proto.body for item in app.get("html")))
            self.assertFalse(chart.call_args.args[2]["recorded"])
            ledger.assert_not_called()
            collector.assert_not_called()
            feed.latest.return_value = Snapshot(candles(now - 4 * MINUTE), now)
            app.run()
            self.assertFalse(list(app.exception))
            self.assertIsNone(chart.call_args.args[2])

    def test_jsonl_collects_resolves_and_displays_after_reopen(self):
        issued = pd.Timestamp.now(tz="UTC").floor("min") - 20 * MINUTE
        target = issued + 15 * MINUTE
        closed = candles(target)
        with TemporaryDirectory() as root:
            first = JsonlForecastLog(root)
            for asset in ("BTC", "ETH", "SOL", "XRP"):
                model = {"at": issued.isoformat(), "target": target.isoformat(), "p_up": .75,
                         "reference": 90., "predicted_usd": 100., "base_rate_up": .5,
                         "version": "jsonl-integration-fixture"}
                with patch("oracle_jsonl.utc_now", return_value=issued.to_pydatetime()):
                    for _ in range(2):
                        recorded, _ = collect(first, asset, Snapshot(candles(issued), issued),
                                              (model, None, ""), issued)
                        self.assertIsNotNone(recorded)
                resolve_due(first, asset, closed, target)
                history = JsonlForecastLog(root).history(asset)
                self.assertEqual(len(history), 1)
                self.assertEqual(history[0]["actual_usd"], closed.iloc[-1].Close)

            with patch.dict("os.environ", {"ATLAS_ORACLE_DATA_DIR": root,
                                           "ATLAS_ORACLE_DATABASE_URL": "",
                                           "ATLAS_ORACLE_EXTERNAL_COLLECTOR": "true",
                                           "ATLAS_COINBASE_AUTHORIZED": "false",
                                           "ATLAS_KALSHI_AUTHORIZED": "false"}), \
                 patch("oracle_prediction_ui.live_chart") as chart:
                app = AppTest.from_string("from oracle_ui import oracle_panel\noracle_panel()", default_timeout=30).run()
                app.radio(key="oracle_performance_view").set_value("Performance & prediction log").run()
                app.radio(key="oracle_forecast_mode").set_value("Coinbase direction research").run()
                self.assertFalse(list(app.exception), [error.message for error in app.exception])
                self.assertEqual(next(m.value for m in app.metric if m.label == "Current streak"), "1 correct")
                self.assertTrue(any("jsonl-integration-fixture" in str(table.value) for table in app.dataframe))
                chart.assert_not_called()

    def test_streamlit_live_oracle_and_outage(self):
        now = pd.Timestamp.now(tz="UTC").floor("min")
        snapshot = Snapshot(candles(now), now)
        feed = Mock()
        feed.latest.return_value = snapshot
        model, _, _ = analyze(snapshot.candles, now)
        saved = {"issued_at": now, "target_at": now + 15 * MINUTE,
                 "probability_up": model["p_up"], "reference_usd": model["reference"],
                 "predicted_usd": model["predicted_usd"], "model_version": model["version"],
                 "base_rate_up": model["base_rate_up"], "actual_usd": None,
                 "resolved_at": None, "reason": None}
        log = Mock()
        log.save.return_value = saved
        log.due.return_value = []
        scored = [dict(saved, issued_at=now - offset * MINUTE,
                       target_at=now - (offset - 15) * MINUTE,
                       actual_usd=saved["reference_usd"] + delta,
                       resolved_at=now)
                  for offset, delta in ((32, 1), (16, -1))]
        log.history.return_value = [*scored, saved]
        log.failures.return_value = []
        with patch.dict("os.environ", {"ATLAS_COINBASE_AUTHORIZED": "true",
                                       "ATLAS_ORACLE_DATABASE_URL": "test fixture",
                                       "ATLAS_KALSHI_AUTHORIZED": "false"}), \
             patch("market_data.quote", side_effect=sample_quote), \
             patch("live_ui.snapshot", return_value=(None, "offline")), \
             patch("urllib.request.urlopen", side_effect=OSError("offline")), \
             patch("oracle_prediction_ui.coinbase_feed", return_value=feed), \
             patch("oracle_prediction_ui.prediction_log", return_value=log), \
             patch("oracle_prediction_ui.start_collector"), \
             patch("oracle_prediction_ui.start_sampler"), \
             patch("oracle_prediction_ui.exchange_quote", return_value={
                 "status": "Live", "price": 100., "event": None}), \
             patch("oracle_prediction_ui.live_chart") as chart:
            app = AppTest.from_string("from oracle_ui import oracle_panel\noracle_panel()", default_timeout=30).run()
            app.radio(key="oracle_forecast_mode").set_value("Coinbase direction research").run()
            self.assertFalse(list(app.exception), [e.message for e in app.exception])
            self.assertTrue(any("Confidence" in item.proto.body for item in app.get("html")))
            self.assertIsNotNone(chart.call_args.args[2])
            log.save.assert_called_once()
            app.radio(key="oracle_performance_view").set_value("Performance & prediction log").run()
            self.assertFalse(list(app.exception), [e.message for e in app.exception])
            self.assertTrue(any("ORACLE PERFORMANCE" in item.value for item in app.markdown))
            self.assertTrue(any("Confidence calibration" in item.value for item in app.markdown))
            self.assertTrue(any("Rolling performance" in item.value for item in app.markdown))
            chart.assert_called_once()
            app.radio(key="oracle_performance_view").set_value("Live chart").run()
            feed.latest.return_value = Snapshot(snapshot.candles, now, "HTTP 503", now + MINUTE)
            app.run()
            self.assertFalse(list(app.exception), [e.message for e in app.exception])
            self.assertTrue(any("Closed candles delayed" in warning.value for warning in app.warning))
            self.assertIsNone(chart.call_args.args[2])


class ForecastLogTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("ATLAS_ORACLE_TEST_DATABASE_URL"), "PostgreSQL test database required")
    def test_persistent_forecast_deduplication_and_resolution(self):
        dsn = os.environ["ATLAS_ORACLE_TEST_DATABASE_URL"]
        now = pd.Timestamp.now(tz="UTC").floor("min")
        model, _, _ = analyze(candles(now), now)
        target = pd.Timestamp(model["target"])
        log = ForecastLog(dsn)
        saved = log.save("BTC", model)
        self.assertIsNotNone(saved)
        expired = dict(model, at=(now - 30 * MINUTE).isoformat(),
                       target=(now - 15 * MINUTE).isoformat())
        self.assertIsNone(log.save("BTC", expired))
        reopened = ForecastLog(dsn)
        self.assertEqual(reopened.save("BTC", dict(model, p_up=.999)), saved)
        self.assertIsNotNone(reopened.save("ETH", model))
        with self.assertRaises(psycopg.Error), reopened.connect() as db:
            db.execute("UPDATE oracle_live_forecasts SET probability_up = .99")
        close = pd.DataFrame({"Close": [model["reference"] + 2]}, index=[target - MINUTE])
        self.assertFalse(reopened.due("BTC", target - MINUTE))
        resolve_due(reopened, "BTC", close, target)
        resolve_due(reopened, "ETH", close.iloc[:0], target + 6 * MINUTE)
        resolve_due(reopened, "BTC", close * 2, target + MINUTE)
        btc = [row for row in ForecastLog(dsn).history("BTC") if row["issued_at"] == now]
        eth = [row for row in reopened.history("ETH") if row["issued_at"] == now]
        self.assertEqual(btc[0]["actual_usd"], model["reference"] + 2)
        self.assertIsNone(eth[0]["actual_usd"])
        self.assertIn("Exact target candle", eth[0]["reason"])

    @unittest.skipUnless(os.environ.get("ATLAS_ORACLE_TEST_DATABASE_URL"), "PostgreSQL test database required")
    def test_restarted_worker_heartbeat_wins_over_late_old_worker(self):
        from datetime import datetime, timedelta, timezone
        from uuid import uuid4
        log = ForecastLog(os.environ["ATLAS_ORACLE_TEST_DATABASE_URL"])
        worker_id = str(uuid4())
        started = datetime.now(timezone.utc) - timedelta(seconds=5)
        log.heartbeat(worker_id, started, 4)
        log.heartbeat(worker_id, started - timedelta(seconds=10), 1)
        workers, _ = log.health()
        row = next(item for item in workers if item["worker_id"] == worker_id)
        self.assertEqual(row["started_at"], started)
        self.assertEqual(row["successful_assets"], 4)

    def test_verified_metrics_and_chart_markers(self):
        now = pd.Timestamp("2026-12-01T13:00:00Z")
        common = {"issued_at": now, "reference_usd": 100., "predicted_usd": 102.,
                  "probability_up": .8, "base_rate_up": .5, "resolved_at": now + 15 * MINUTE}
        rows = [dict(common, actual_usd=103.), dict(common, actual_usd=99.),
                dict(common, actual_usd=None), dict(common, actual_usd=None, resolved_at=None)]
        frame = performance_frame(rows)
        self.assertEqual(list(frame.status), ["Correct", "Incorrect", "Unverifiable", "Pending"])
        scores = comparison(frame)
        self.assertAlmostEqual(scores.loc["Oracle", "Accuracy"], .5)
        self.assertAlmostEqual(scores.loc["Oracle", "Price MAE (USD)"], 2.)
        calibrate = calibration(frame.loc[frame.actual_usd.notna()])
        self.assertEqual(calibrate["Forecasts"].sum(), 2)
        marker = chart_payload(candles(now), None, frame.iloc[:1].to_dict("records"))["markers"][0]
        self.assertIn("Correct", marker["text"])
