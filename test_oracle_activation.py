"""Offline integration coverage for Kalshi-only activation and separate proxy trials."""

from datetime import datetime, timedelta, timezone
import json
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import pandas as pd

from atlas_discord import Publisher
from oracle_coinbase_proxy import proxy_forecast, save_proxy
from oracle_contract_data import official_terms
from oracle_contract_service import ContractArchive
from oracle_feed import Snapshot
from oracle_reference import CHANNEL, FAST, ReferenceSubscriptions
from test_oracle_contract import market
from test_oracle_integration import candles


class ReferenceTests(TestCase):
    def test_market_quotes_continue_on_same_wire_after_reference_denial(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from market_streams import KalshiStream
        from test_market_streams import key_pem

        now = datetime(2026, 12, 8, 12, tzinfo=timezone.utc)
        contract = market(now)
        ticker = contract["ticker"]
        stream = KalshiStream("fixture", key_pem(Ed25519PrivateKey.generate()), reference=True)
        stream.connected = True
        stream.contracts["BTC"] = contract
        socket = Mock()
        frames = iter([
            {"type": "error", "id": 2, "msg": {"code": 9, "msg": "permission denied"}},
            {"type": "subscribed", "msg": {"channel": "ticker", "sid": 11}},
            {"type": "subscribed", "msg": {"channel": "trade", "sid": 12}},
            {"type": "subscribed", "msg": {"channel": "orderbook_delta", "sid": 13}},
            {"type": "ticker", "sid": 11, "msg": {"market_ticker": ticker, "ts_ms": int(now.timestamp()*1000),
                                                 "yes_bid_dollars": ".4", "yes_ask_dollars": ".5"}},
        ])

        def receive(**kwargs):
            frame = next(frames, None)
            if frame is None:
                stream.stop.set()
                raise TimeoutError
            return json.dumps(frame)

        socket.recv.side_effect = receive
        with patch("market_streams.time.time", return_value=now.timestamp()):
            stream.session(socket)
        subscriptions = [json.loads(call.args[0])["params"]["channels"] for call in socket.send.call_args_list]
        self.assertIn([CHANNEL], subscriptions)
        self.assertEqual(stream.view("BTC", now.timestamp())["yes_bid"], .4)
        self.assertEqual(stream.reference_diagnostics("BRTI", now)[0]["Status"], "Access denied")

    def test_denial_missing_index_stale_and_fast_isolation(self):
        now = datetime(2026, 12, 8, 12, tzinfo=timezone.utc)
        ts = now.timestamp()
        reference = ReferenceSubscriptions(("BRTI", "ETHUSD_RTI"), fast=True)
        commands = []

        def send(command, params):
            commands.append((command, params))
            return len(commands)

        reference.start(send, ts)
        self.assertEqual([cmd[1]["channels"][0] for cmd in commands], [CHANNEL, FAST])
        self.assertTrue(reference.apply({"type": "subscribed", "id": 1, "msg": {"channel": CHANNEL, "sid": 9}},
                                        send, ts))
        self.assertEqual(commands[-1][1]["action"], "indexlist")
        reference.apply({"type": CHANNEL + "_indexlist", "id": 3, "msg": {"index_ids": ["BRTI"]}}, send, ts)
        reference.apply({"type": "error", "id": 2, "msg": {"code": 9, "msg": "permission denied"}}, send, ts)
        self.assertEqual([r["Status"] for r in reference.diagnostics("ETHUSD_RTI", ts, True, "")],
                         ["Index not offered by channel", "Access denied"])
        reference.apply({"type": CHANNEL, "sid": 9, "seq": 1, "msg": {
            "index_id": "BRTI", "data": json.dumps({"id": "BRTI", "type": "value",
                                                    "time": int(ts * 1000), "value": "100"})}}, send, ts)
        self.assertEqual(reference.diagnostics("BRTI", ts + 4, True, "")[0]["Status"], "Stale data")
        self.assertFalse(reference.apply({"type": "ticker", "sid": 2}, send, ts))
        reference.apply({"type": "subscribed", "id": 10, "msg": {"channel": FAST, "sid": 10}}, send, ts)
        reference.apply({"type": FAST, "sid": 10, "seq": 1,
                         "msg": {"index_id": "BRTI", "source_ts_ms": int(ts * 1000), "value_usd": "105"}}, send, ts)
        self.assertEqual(reference.view("BRTI", now)[-1]["price"], 100)
        reference.apply({"type": CHANNEL, "sid": 9, "seq": 4, "msg": {"index_id": "BRTI"}}, send, ts)
        self.assertEqual(commands[-1][0], "unsubscribe")
        self.assertEqual(commands[-1][1]["sids"], [9])
        self.assertFalse(reference.view("BRTI", now))
        unsubscribe_id = len(commands)
        self.assertTrue(reference.apply({"type": "unsubscribed", "id": unsubscribe_id, "sid": 9}, send, ts))
        self.assertEqual(commands[-1][0], "subscribe")
        self.assertEqual(commands[-1][1]["channels"], [CHANNEL])
        self.assertFalse(reference.view("BRTI", now))


class ProxyTests(TestCase):
    def test_proxy_forecast_resolves_and_notifies_in_separate_ledger(self):
        now = pd.Timestamp("2026-12-08T12:10:01Z")
        row = market(now)
        terms = official_terms("BTC", row)
        snapshot = Snapshot(candles(now.floor("min")), now)
        estimate = proxy_forecast(terms, snapshot, now, simulate=True)
        self.assertIsNotNone(estimate)
        self.assertIn("Coinbase", estimate["source"])
        self.assertEqual(estimate["simulation"]["paths"], 1024)
        self.assertIsNone(proxy_forecast(terms, snapshot, terms.closes - timedelta(seconds=50)))
        with TemporaryDirectory() as root:
            ledger = ContractArchive(root)
            with patch("oracle_coinbase_proxy.utc_now", return_value=now):
                save_proxy(ledger, terms, now, 5, estimate)
                save_proxy(ledger, terms, now, 5, estimate)
            self.assertEqual(len(ContractArchive(root).experiments.values()), 1)
            self.assertFalse(ledger.forecasts.values())
            settled = terms.closes + timedelta(seconds=5)
            result = {**row, "target": str(terms.target), "result": "yes", "settlement_index": "50001",
                      "settled_at": settled, "source": "Kalshi finalized market REST"}
            ledger.resolve(settled, get_settlement=lambda _: result)
            self.assertEqual(ledger.settled()[terms.ticker]["result"], "yes")
            publisher = Publisher(root, Mock(), None, "https://discord.com/api/webhooks/123/example",
                                  contracts=ledger)
            publisher.publish_experiments()
            publisher.publish_experiments()
            publisher.publish_kalshi_report(settled)
            ids = [event["id"] for event in publisher.outbox.events.values()]
            self.assertEqual([key.split(":", 1)[0] for key in ids],
                             ["proxy-prediction", "proxy-result", "kalshi-accuracy"])
