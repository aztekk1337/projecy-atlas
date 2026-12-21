"""Contract-aware tests. Synthetic features test gating, never seed production."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest

from atlas_discord import Publisher
from oracle_contract_data import official_terms
from oracle_contract_model import CHECKPOINTS, features, train
from oracle_contract_service import ContractArchive
from oracle_jsonl import utc_now


def market(now, strike=50000.):
    opened = now.replace(minute=now.minute // 15 * 15, second=0, microsecond=0)
    closes = opened + timedelta(minutes=15)
    return {
        "ticker": "KXBTC15M-FIXTURE", "open": opened.isoformat(), "close": closes.isoformat(),
        "floor_strike": strike, "strike_type": "greater_or_equal",
        "rules": "If the simple average of the sixty seconds of CF Benchmarks' BRTI before close "
                 "is at least the simple average of the sixty seconds of CF Benchmarks' BRTI "
                 "before open, then the market resolves to Yes.",
        "secondary_rules": "Rounded to the nearest 2 decimal places.",
    }


def ticks(at):
    return [
        {"source_ms": int(at.timestamp() * 1000) - (59-i) * 1000,
         "price": 50000 + i, "window": None, "received": at.timestamp()}
        for i in range(60)
    ]


class ContractTests(TestCase):
    def test_strike_is_never_inferred_or_transferred_to_another_asset(self):
        now = utc_now()
        row = market(now)
        terms = official_terms("BTC", row)
        self.assertEqual(terms.target, Decimal("50000.0"))
        self.assertIsNone(official_terms("BTC", dict(row, floor_strike=None, yes_sub_title="Target Price: $1")))
        self.assertIsNone(official_terms("ETH", row))
        sol = dict(row, ticker="KXSOL15M-FIXTURE", floor_strike=60.314,
                   rules=row["rules"].replace("BRTI", "SOLUSDRTI"),
                   secondary_rules="Rounded to the nearest 4 decimal places.")
        self.assertEqual(official_terms("SOL", sol).precision, 4)
        self.assertIsNone(official_terms("BTC", dict(row, rules="Some other contract")))
        self.assertIsNone(official_terms("BTC", dict(row, strike_type="greater")))

    def test_features_reject_stale_and_future_source_or_wrong_final_average(self):
        terms = official_terms("BTC", market(utc_now()))
        now = terms.closes - timedelta(minutes=5)
        obs = {"volume": 100., "source": now.timestamp()}
        points = ticks(now)
        feature = features(terms, points, obs, now)
        self.assertEqual(feature[0], 300)
        self.assertGreater(feature[1], 0)
        self.assertIsNone(features(terms, ticks(now - timedelta(seconds=4)), obs, now))
        self.assertIsNone(features(terms, points, {"volume": 100, "source": now.timestamp()+1}, now))
        now = terms.closes - timedelta(seconds=30)
        points = ticks(now)
        obs["source"] = now.timestamp()
        self.assertIsNone(features(terms, points, obs, now))
        points[-1]["window"] = {"window_start_ts_ms": int(terms.closes.timestamp() * 1000) - 60_000,
                                "window_end_ts_exclusive": int(now.timestamp() * 1000),
                                "window_size": 30, "value": "50000.35"}
        self.assertIsNotNone(features(terms, points, obs, now))

    def test_train_is_chronological_and_requires_authoritative_labels_at_each_checkpoint(self):
        examples, outcomes = [], {}
        start = datetime(2025, 1, 1, tzinfo=timezone.utc)
        for i in range(100):
            closes = start + timedelta(minutes=15 * (i + 1))
            ticker = f"KXBTC15M-{i}"
            result = "yes" if i % 2 else "no"
            outcomes[ticker] = {"result": result, "settled_at": (closes + timedelta(seconds=5)).isoformat(),
                                "close": closes.isoformat(), "source": "Kalshi finalized market REST"}
            for level in CHECKPOINTS:
                sec = level * 60 - 1
                examples.append({"ticker": ticker, "asset": "BTC", "close": closes.isoformat(),
                                 "as_of": (closes - timedelta(seconds=sec)).isoformat(),
                                 "features": [sec, 1 if i % 2 else -1, .1, .1, 5, .2]})
        model = train(examples, outcomes, "BTC")
        self.assertEqual(set(model.scores), set(CHECKPOINTS))
        self.assertGreater(model.probability([59, 1, .1, .1, 5, .2]), .5)
        self.assertIsNone(model.probability([1, 1, .1, .1, 5, .2]))
        bogus = {key: dict(row, source="Coinbase") for key, row in outcomes.items()}
        self.assertIsNone(train(examples, bogus, "BTC"))

    def test_immutable_checkpoint_stays_separate_and_discord_deduplicates(self):
        real = utc_now()
        terms = official_terms("BTC", market(real))
        issued = terms.closes - timedelta(minutes=5)
        with TemporaryDirectory() as tmp:
            archive = ContractArchive(tmp)
            estimator = Mock(version="fixture")
            with patch("oracle_contract_service.utc_now", return_value=issued):
                key = archive.save_forecast(terms, issued, [300, .01, .1, .1, 5, .1], estimator, .7)
                self.assertIsNone(archive.save_forecast(terms, issued, [300]*6, estimator, .99))
            row, = archive.forecasts.values()
            self.assertEqual(row["probability_yes"], .7)
            worker = Publisher(tmp, Mock(), Mock(), "https://discord.com/api/webhooks/123/example",
                               contracts=archive)
            worker.publish_contracts()
            worker.publish_contracts()
            self.assertEqual([event["id"] for event in worker.outbox.events.values()],
                             ["kalshi-prediction:" + key])

    def test_resolution_publishes_only_matching_finalized_result(self):
        terms = official_terms("BTC", market(utc_now()))
        issued = terms.closes - timedelta(minutes=5)
        done = terms.closes + timedelta(seconds=4)
        fields = [300, .01, .1, .1, 5, .1]
        result = {**market(issued), "target": str(terms.target), "result": "yes",
                  "settlement_index": "50001", "settled_at": done.isoformat(),
                  "source": "Kalshi finalized market REST"}
        with TemporaryDirectory() as tmp:
            archive = ContractArchive(tmp)
            archive.inputs(terms, issued, fields)
            with patch("oracle_contract_service.utc_now", return_value=issued):
                key = archive.save_forecast(terms, issued, fields, Mock(version="fixture"), .7)
            worker = Publisher(tmp, Mock(), Mock(), "https://discord.com/api/webhooks/123/example",
                               contracts=archive)
            worker.publish_contracts()
            archive.resolve(terms.closes, lambda ticker: result)
            self.assertFalse(archive.settled())
            archive.resolve(done, lambda ticker: dict(result, settlement_index="49999"))
            self.assertFalse(archive.settled())
            archive.resolve(done, lambda ticker: result)
            self.assertEqual(archive.performance("BTC")[0]["Accuracy"], 1)
            worker.publish_contracts()
            worker.publish_contracts()
            self.assertEqual({event["id"] for event in worker.outbox.events.values()},
                             {"kalshi-prediction:" + key, "kalshi-result:" + key})

    def test_default_contract_ui_has_one_clock_and_no_crypto_direction(self):
        now = utc_now()
        row = market(now)
        quote = {"contract": row, "status": "Live", "yes_bid": .04, "yes_ask": .05,
                 "no_bid": .95, "no_ask": .96}
        with patch("oracle_contract_ui.contract_quote", return_value=quote), \
             patch("oracle_contract_ui.server_opt_in", return_value=False):
            app = AppTest.from_string(
                "from oracle_contract_ui import contract_panel\ncontract_panel('BTC')"
            ).run()
        self.assertFalse(list(app.exception), [error.message for error in app.exception])
        self.assertEqual(sum(m.label == "Time left" for m in app.metric), 1)
        self.assertEqual(next(m.value for m in app.metric if m.label == "Experimental YES"), "Unavailable")
        self.assertIn("**YES** 4.0¢ / 5.0¢", [item.value for item in app.caption])

    def test_live_chart_accepts_a_cached_stream_with_the_original_signature(self):
        class CachedStream:
            def reference_ticks(self, index, now):
                self.index = index
                return ticks(now)

        stream = CachedStream()
        quote = {"contract": market(utc_now()), "status": "Live"}
        with patch("oracle_contract_ui.contract_quote", return_value=quote), \
             patch("oracle_contract_ui.reference_connection_status", return_value=(stream, None)), \
             patch("oracle_contract_ui.server_opt_in", return_value=False), \
             patch("oracle_contract_ui.benchmark_chart") as chart:
            app = AppTest.from_string(
                "from oracle_contract_ui import contract_panel\ncontract_panel('BTC', kalshi_only=True)"
            ).run()
        self.assertFalse(list(app.exception), [error.message for error in app.exception])
        self.assertEqual(stream.index, "BRTI")
        self.assertEqual(len(chart.call_args.args[1]), 60)

    def test_live_chart_survives_mixed_socket_and_subscription_versions(self):
        class OriginalSubscription:
            def view(self, index, now):
                return ticks(now)

        class MixedStream:
            connected = True

            def __init__(self, reference):
                self.reference = reference

            def reference_ticks(self, index, now, limit=360):
                return self.reference.view(index, now, limit=limit)

        quote = {"contract": market(utc_now()), "status": "Live"}
        for subscription, count in ((OriginalSubscription(), 60), (Mock(view=Mock(side_effect=TypeError)), 0)):
            with self.subTest(reference_available=bool(subscription)):
                stream = MixedStream(subscription)
                with patch("oracle_contract_ui.contract_quote", return_value=quote), \
                     patch("oracle_contract_ui.reference_connection_status", return_value=(stream, None)), \
                     patch("oracle_contract_ui.server_opt_in", return_value=False), \
                     patch("oracle_contract_ui.benchmark_chart") as chart:
                    app = AppTest.from_string(
                        "from oracle_contract_ui import contract_panel\ncontract_panel('BTC', kalshi_only=True)"
                    ).run()
                self.assertFalse(list(app.exception), [error.message for error in app.exception])
                self.assertEqual(len(chart.call_args.args[1]), count)
                if not count:
                    self.assertTrue(any("Waiting for a compatible feed snapshot" in item.value for item in app.caption))
