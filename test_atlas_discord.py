"""Exercise the actual durable storage and Discord protocol without sending messages."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from atlas_discord import Publisher, accuracy_text, forecast_event
from atlas_discord_bot import create_bot, reply
from discord_delivery import Outbox, post, webhook_url
from oracle_jsonl import Journal, JsonlForecastLog, utc_now

URL = "https://discord.com/api/webhooks/123456789/fixture_only"


def model(now):
    issued = (now - timedelta(minutes=2)).replace(second=0, microsecond=0)
    return {"at": issued.isoformat(), "target": (issued + timedelta(minutes=15)).isoformat(),
            "version": "fixture-v1", "reference": 100., "predicted_usd": 102.,
            "p_up": .68, "base_rate_up": .5}


class AtlasDiscordTests(unittest.TestCase):
    def test_concurrent_jsonl_issuance_immutable_outcome_and_restart(self):
        with TemporaryDirectory() as tmp:
            now = utc_now()
            prediction = model(now)
            with ThreadPoolExecutor(max_workers=4) as pool:
                records = list(pool.map(lambda p: JsonlForecastLog(tmp).save("BTC", {**prediction, "p_up": p}),
                                        [.51, .60, .62, .70]))
            self.assertTrue(all(item == records[0] for item in records))
            log = JsonlForecastLog(tmp)
            issued = records[0]["issued_at"]
            target = records[0]["target_at"]
            with self.assertRaises(ValueError):
                log.settle([("BTC", issued, target, now, 103., None)])
            self.assertEqual(len(log.due("BTC", target)), 1)
            log.settle([("BTC", issued, target, target, 103., None)])
            log.settle([("BTC", issued, target, target, 999., None)])
            reopened = JsonlForecastLog(tmp)
            row, = reopened.changes("BTC", now - timedelta(minutes=1))
            self.assertEqual(row["actual_usd"], 103.)
            self.assertEqual(row["probability_up"], records[0]["probability_up"])
            self.assertIn("Correct", forecast_event(row, resolved=True)[1]["title"])
            self.assertIn("100.0%", accuracy_text([row], target))
            self.assertFalse(reopened.due("BTC", target))

    def test_incomplete_tail_is_recovered_without_altering_committed_lines(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "fixture.jsonl"
            journal = Journal(path)
            journal.put("first", {"name": "first"})
            original = path.read_bytes()
            with path.open("ab") as stream:
                stream.write(b'{"id":')
            reopened = Journal(path)
            reopened.put("second", {"name": "second"})
            self.assertEqual([row["name"] for row in reopened.values()], ["first", "second"])
            self.assertTrue(path.read_bytes().startswith(original))

    def test_webhook_retries_rate_limit_and_never_replays_confirmed_or_inflight_events(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            now = Mock(return_value=100.)
            send = Mock(side_effect=[("retry", 7, None), ("sent", 0, "confirmed")])
            queue = Outbox(root, URL, send, now)
            self.assertTrue(queue.queue("prediction:id", {"title": "Prediction"}))
            self.assertFalse(queue.queue("prediction:id", {"title": "Duplicate"}))
            queue.flush()
            queue.flush()
            self.assertEqual(send.call_count, 1)
            now.return_value = 107.
            reopened = Outbox(root, URL, send, now)
            reopened.flush()
            reopened.flush()
            self.assertEqual(send.call_count, 2)
            queue.queue("result:id", {"title": "Result"})
            queue.delivery.put("result:id", {"status": "inflight"})
            reopened.flush()
            self.assertEqual(send.call_count, 2)
            with reopened.delivery.open():
                self.assertEqual(reopened.delivery.entries["result:id"]["status"], "uncertain")

    def test_http_webhook_has_no_mentions_and_parses_discord_retry_after(self):
        opener = Mock()
        opener.open.side_effect = HTTPError(URL, 429, "", {}, BytesIO(b'{"retry_after":3.5}'))
        self.assertEqual(post(webhook_url(URL), {"title": "Oracle"}, opener), ("retry", 3.5, None))
        request = opener.open.call_args.args[0]
        self.assertEqual(json.loads(request.data)["allowed_mentions"], {"parse": []})
        self.assertTrue(request.full_url.endswith("?wait=true"))
        with self.assertRaisesRegex(ValueError, "Invalid Discord webhook URL"):
            webhook_url("https://other.example/api/webhooks/123456789/fixture_only")

    def test_publisher_deduplicates_predictions_results_and_significant_alerts(self):
        with TemporaryDirectory() as tmp:
            now = utc_now()
            log = JsonlForecastLog(tmp)
            row = log.save("BTC", model(now))
            feed = Mock()
            feed.latest.return_value = None
            kalshi = Mock()
            kalshi.view.return_value = {"status": "Live", "contract": {"ticker": "fixture",
                                        "close": (now + timedelta(minutes=10)).isoformat()},
                                        "yes_bid": .40, "yes_ask": .42}
            scan = {"at": now.isoformat(), "status": "BOUGHT", "new_trades": 1,
                    "decisions": ["Simulated BUY only"]}
            publisher = Publisher(tmp, log, feed, URL, kalshi, lambda: scan)
            now = utc_now()
            publisher.publish_forecasts(now)
            publisher.publish_forecasts(now)
            publisher.publish_report(now)
            publisher.publish_report(now)
            publisher.bloodhunt_alerts(now)
            publisher.next_bloodhunt = 0
            publisher.bloodhunt_alerts(now)
            publisher.market_alerts(now)
            kalshi.view.return_value["yes_bid"] = .51
            kalshi.view.return_value["yes_ask"] = .53
            publisher.market_alerts(now + timedelta(minutes=1))
            publisher.market_alerts(now + timedelta(minutes=6))
            later = row["target_at"] + timedelta(seconds=1)
            log.settle([("BTC", row["issued_at"], row["target_at"], row["target_at"], 103., None)])
            publisher.publish_forecasts(later)
            reopened = Publisher(tmp, log, feed, URL)
            reopened.publish_forecasts(later)
            events = publisher.outbox.events.values()
            self.assertEqual(sum(e["id"].startswith("prediction:") for e in events), 1)
            self.assertEqual(sum(e["id"].startswith("result:") for e in events), 1)
            self.assertEqual(sum(e["id"].startswith("accuracy:") for e in events), 1)
            self.assertEqual(sum(e["id"].startswith("bloodhunt:") for e in events), 1)
            self.assertEqual(sum(e["id"].startswith("kalshi:") for e in events), 1)
            self.assertIn("P(up)", reply("oracle", "BTC", log, publisher.state, later))

    def test_feed_alerts_require_a_transition_and_debounce(self):
        with TemporaryDirectory() as tmp:
            publisher = Publisher(tmp, JsonlForecastLog(tmp), Mock(), URL)
            now = utc_now()
            for _ in range(3):
                publisher.feed_status("Coinbase BTC", True, now)
            self.assertEqual(publisher.outbox.events.values(), [])
            later = now + timedelta(minutes=3)
            for _ in range(4):
                publisher.feed_status("Coinbase BTC", False, later)
            for _ in range(4):
                publisher.feed_status("Coinbase BTC", True, later + timedelta(minutes=3))
            titles = [event["embed"]["title"] for event in publisher.outbox.events.values()]
            self.assertEqual(titles, ["Coinbase BTC · disconnected or stale", "Coinbase BTC · reconnected"])

    def test_optional_commands_are_guild_scoped(self):
        try:
            import discord
        except ImportError:
            self.skipTest("Optional bot dependency unavailable")
        with TemporaryDirectory() as tmp:
            log = JsonlForecastLog(tmp)
            _, tree = create_bot(log, Journal(Path(tmp) / "state"), 123)
            names = {command.name for command in tree.get_commands(guild=discord.Object(id=123))}
            self.assertEqual(names, {"oracle", "accuracy", "kalshi", "bloodhunt", "status", "history"})
            self.assertEqual(tree.get_commands(), [])
