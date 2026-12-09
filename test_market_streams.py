"""Regression tests for official market messages, readiness and recovery."""

import base64
from datetime import datetime, timezone
import json
import time
import unittest
from unittest.mock import Mock

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa
from websockets.exceptions import InvalidStatus
from websockets.datastructures import Headers
from websockets.http11 import Response

from market_streams import CoinbaseStream, KalshiStream, RecoverStream, kalshi_headers, latency_summary, retry_delay


def key_pem(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode()


class MarketStreamTests(unittest.TestCase):
    def test_kalshi_headers_verify_for_both_official_algorithms(self):
        message = b"1234GET/trade-api/ws/v2"
        for key in (ed25519.Ed25519PrivateKey.generate(), rsa.generate_private_key(
                public_exponent=65537, key_size=2048)):
            headers = kalshi_headers("fixture", key, 1234)
            signature = base64.b64decode(headers["KALSHI-ACCESS-SIGNATURE"])
            if isinstance(key, rsa.RSAPrivateKey):
                key.public_key().verify(signature, message, padding.PSS(
                    mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.DIGEST_LENGTH),
                    hashes.SHA256())
            else:
                key.public_key().verify(signature, message)
            self.assertEqual(headers["KALSHI-ACCESS-TIMESTAMP"], "1234")

    def test_coinbase_trade_book_and_disconnected_state(self):
        stream = CoinbaseStream()
        now = time.time()
        wire = datetime.fromtimestamp(now - .2, timezone.utc).isoformat()
        stream.connected = True
        stream.apply({"type": "ticker", "product_id": "BTC-USD", "time": wire, "price": "102"}, now)
        stream.apply({"type": "snapshot", "product_id": "BTC-USD", "bids": [["100", "2"]],
                      "asks": [["103", "2"]]}, now)
        stream.apply({"type": "l2update", "product_id": "BTC-USD", "time": wire,
                      "changes": [["buy", "101", "1"]]}, now)
        self.assertEqual(stream.view("BTC", now)["price"], 102)
        self.assertEqual(stream.view("BTC", now)["bid"], 101)
        self.assertEqual(stream.view("BTC", now)["status"], "Live")
        self.assertEqual(stream.view("BTC", now + 6)["status"], "Delayed")
        self.assertEqual(stream.view("BTC", now + 31)["status"], "Stale")
        stream.connected = False
        self.assertEqual(stream.view("BTC", now)["status"], "Disconnected")
        self.assertIsNone(stream.view("BTC", now)["bid"])
        stream.reset()
        self.assertIsNone(stream.view("BTC", now)["price"])

    def test_kalshi_quote_levels_sequence_and_lifecycle(self):
        stream = KalshiStream("fixture", key_pem(ed25519.Ed25519PrivateKey.generate()))
        now = time.time()
        ticker = "KXBTC15M-FIXTURE"
        closes = datetime.fromtimestamp(now + 60, timezone.utc).isoformat()
        stream.contracts["BTC"] = {"ticker": ticker, "open": datetime.fromtimestamp(now - 60, timezone.utc).isoformat(), "close": closes}
        stream.connected = True
        stream.apply({"type": "orderbook_snapshot", "sid": 3, "seq": 10,
                      "msg": {"market_ticker": ticker, "yes_dollars_fp": [[".20", "2"]],
                              "no_dollars_fp": [[".70", "8"]]}}, now, {ticker})
        self.assertEqual(stream.view("BTC", now)["status"], "Delayed")
        delta = {"market_ticker": ticker, "side": "yes", "price_dollars": ".25",
                 "delta_fp": "4", "ts_ms": int(now * 1000)}
        stream.apply({"type": "orderbook_delta", "sid": 3, "seq": 11, "msg": delta}, now, {ticker})
        quote = stream.view("BTC", now)
        self.assertEqual((quote["yes_bid"], quote["yes_ask"], quote["no_bid"], quote["no_ask"]),
                         (.25, .30, .70, .75))
        with self.assertRaises(RecoverStream):
            stream.apply({"type": "orderbook_delta", "sid": 3, "seq": 13, "msg": delta}, now, {ticker})
        stream.apply({"type": "market_lifecycle_v2",
                      "msg": {"market_ticker": ticker, "event_type": "determined"}}, now, {ticker})
        self.assertIsNone(stream.view("BTC", now)["contract"])
        self.assertTrue(stream.wakeup.is_set())

    def test_rate_limited_handshake_honors_provider_delay(self):
        error = InvalidStatus(Response(429, "Too Many Requests", Headers({"Retry-After": "37"})))
        self.assertEqual(retry_delay(error), 37)

    def test_contract_rollover_waits_for_unsubscribe_before_resubscribe(self):
        stream = KalshiStream("fixture", key_pem(ed25519.Ed25519PrivateKey.generate()))
        old, new = {"KXBTC15M-OLD"}, {"KXBTC15M-NEW"}
        active = old
        responses = iter([
            {"type": "subscribed", "msg": {"channel": "ticker", "sid": 1}},
            {"type": "subscribed", "msg": {"channel": "trade", "sid": 2}},
            {"type": "subscribed", "msg": {"channel": "orderbook_delta", "sid": 3}},
            {"type": "unsubscribed", "sid": 1},
            {"type": "unsubscribed", "sid": 2},
            {"type": "unsubscribed", "sid": 3},
        ])
        socket = Mock()
        stream.active = lambda: active

        def receive(timeout):
            nonlocal active
            message = next(responses, None)
            if message is None:
                stream.stop.set()
                raise TimeoutError
            if message.get("msg", {}).get("sid") == 3:
                active = new
            return json.dumps(message)

        socket.recv.side_effect = receive
        stream.session(socket)
        commands = [json.loads(call.args[0]) for call in socket.send.call_args_list]
        self.assertEqual([command["cmd"] for command in commands],
                         ["subscribe", "subscribe", "unsubscribe", "subscribe"])
        self.assertEqual(commands[-1]["params"]["market_tickers"], list(new))

    def test_shared_connection_reconnects_and_resubscribes_after_transport_loss(self):
        from contextlib import contextmanager
        from threading import Event

        opened = []
        fresh = Event()

        class TestSocket:
            def __init__(self, index, owner):
                self.index, self.owner = index, owner

            def send(self, message):
                opened.append(json.loads(message)["channels"])

            def recv(self, timeout):
                if self.index == 0:
                    raise OSError("fixture disconnect")
                fresh.set()
                self.owner.stop.wait(.05)
                raise TimeoutError

        attempts = []

        @contextmanager
        def dial(url, **kwargs):
            attempts.append(url)
            yield TestSocket(len(attempts) - 1, stream)

        stream = CoinbaseStream(dial=dial)
        try:
            stream.start()
            self.assertTrue(fresh.wait(5))
            self.assertEqual(len(attempts), 2)
            self.assertEqual(opened, [["ticker", "matches", "level2_batch", "heartbeat"]] * 2)
        finally:
            stream.stop.set()
            stream.worker.join(timeout=2)


    def test_latency_stats_require_samples_and_use_nearest_rank_p95(self):
        self.assertIsNone(latency_summary([])["p95_ms"])
        sample = latency_summary(list(range(1, 21)))
        self.assertEqual(sample, {"samples": 20, "median_ms": 10.5, "p95_ms": 19, "max_ms": 20})
