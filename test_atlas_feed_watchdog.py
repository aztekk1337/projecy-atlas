"""Deterministic watchdog coverage for the supplied Atlas reliability patch."""

from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import Mock

from atlas_feed_watchdog import FAST, PRIMARY, ReferenceWatchdog, queue_runtime_health, resubscribe_reference
from oracle_reference import ReferenceSubscriptions


class WatchdogTests(TestCase):
    def setUp(self):
        self.ref = ReferenceSubscriptions(("BRTI",), fast=True)
        self.send = Mock(side_effect=range(5, 30))
        self.ref.start(self.send, 100.)
        self.monitor = ReferenceWatchdog(jitter=lambda: 0)

    def tick(self, channel, now):
        self.ref.ticks[channel, "BRTI"].append({"source_ms": int(now * 1000), "received": now})

    def test_missing_primary_ack_reconnects(self):
        self.ref.errors[FAST] = ("Disabled", None)
        self.assertIsNone(self.monitor.poll(self.ref, 100, 0))
        result = self.monitor.poll(self.ref, 116, 16)
        self.assertEqual((result.channel, result.action), (PRIMARY, "reconnect"))
        self.assertIsNone(self.monitor.poll(self.ref, 117, 17))

    def test_silent_optional_feed_is_resubscribed_without_primary_reset(self):
        self.ref.sids = {20: PRIMARY, 21: FAST}
        self.tick(PRIMARY, 100)
        self.monitor.poll(self.ref, 100, 0)
        self.tick(PRIMARY, 116)
        result = self.monitor.poll(self.ref, 116, 16)
        self.assertEqual((result.channel, result.action), (FAST, "resubscribe"))
        resubscribe_reference(self.ref, result, self.send, 116)
        self.assertEqual(self.ref.sids, {20: PRIMARY})
        self.assertTrue(self.ref.ticks[PRIMARY, "BRTI"])
        self.send.assert_called_with("unsubscribe", {"sids": [21]})
        self.assertEqual(self.send.call_count, 3)
        self.assertFalse(self.ref.apply({"type": "unsubscribed", "id": 99, "sid": 21}, self.send, 117))
        self.assertEqual(self.send.call_count, 3)
        self.assertTrue(self.ref.apply({"type": "unsubscribed", "id": 7, "sid": 21}, self.send, 118))
        self.send.assert_called_with("subscribe", {"channels": [FAST], "index_ids": ["BRTI"]})
        self.assertEqual(self.send.call_count, 4)

    def test_missing_unsubscribe_ack_reconnects_on_monotonic_deadline(self):
        self.ref.sids = {20: PRIMARY}
        self.ref.errors[FAST] = ("Disabled", None)
        self.monitor.poll(self.ref, 100, 0)
        recovery = self.monitor.poll(self.ref, 116, 16)
        resubscribe_reference(self.ref, recovery, self.send, 116)
        self.assertIsNone(self.monitor.poll(self.ref, 116, 16))
        self.assertIsNone(self.monitor.poll(self.ref, 89000, 25))
        retry = self.monitor.poll(self.ref, 115, 26)
        self.assertEqual((retry.channel, retry.action), (PRIMARY, "reconnect"))
        self.assertEqual(self.send.call_count, 3)

    def test_unacknowledged_optional_subscribe_retries_and_ignores_late_ack(self):
        self.ref.sids = {20: PRIMARY}
        self.tick(PRIMARY, 100)
        self.monitor.poll(self.ref, 100, 0)
        self.tick(PRIMARY, 116)
        recovery = self.monitor.poll(self.ref, 116, 16)
        self.assertEqual((recovery.channel, recovery.action), (FAST, "resubscribe"))
        resubscribe_reference(self.ref, recovery, self.send, 116)
        self.ref.apply({"type": "subscribed", "id": 6, "msg": {"channel": FAST, "sid": 55}},
                       self.send, 117)
        self.send.assert_called_with("unsubscribe", {"sids": [55]})
        self.assertEqual(self.ref.sids, {20: PRIMARY})

    def test_entitlement_error_is_not_retried(self):
        self.ref.errors[FAST] = ("Access denied", 9)
        self.ref.errors[PRIMARY] = ("Access denied", 9)
        self.monitor.poll(self.ref, 100, 0)
        self.assertIsNone(self.monitor.poll(self.ref, 200, 100))

    def test_freshness_uses_source_and_receipt(self):
        for tick in ({"source_ms": 96000, "received": 99.}, {"source_ms": 99000, "received": 101.},
                     {"source_ms": 99000, "received": 95.}):
            self.assertFalse(ReferenceWatchdog.fresh(tick, 100.))
        self.assertTrue(ReferenceWatchdog.fresh({"source_ms": 98000, "received": 99.}, 100.))

    def test_hourly_notifications_are_deduplicated_in_process(self):
        publisher = Mock(spec=["notify"])
        instant = datetime(2026, 12, 9, tzinfo=timezone.utc)
        queue_runtime_health(publisher, instant)
        queue_runtime_health(publisher, instant)
        queue_runtime_health(publisher, instant.replace(hour=1))
        self.assertEqual(publisher.notify.call_count, 3)


class WebSocketRecoveryTests(TestCase):
    def test_real_local_socket_recovers_silent_primary_and_optional_stream(self):
        import json
        from threading import Thread
        from time import monotonic, sleep, time
        from websockets.exceptions import ConnectionClosed
        from websockets.sync.client import connect
        from websockets.sync.server import serve
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from market_streams import KalshiStream
        from test_market_streams import key_pem

        accepted, scoped = [], []

        def handle(ws):
            accepted.append(bool(ws.request.headers.get("KALSHI-ACCESS-SIGNATURE")))
            attempt = len(accepted)
            if attempt == 1:
                try:
                    for _ in ws:
                        pass  # Keep the socket live while ignoring every subscribe.
                except ConnectionClosed:
                    pass
                return
            sids, seq, next_sid = {}, {}, 10
            while True:
                try:
                    message = json.loads(ws.recv(timeout=.06))
                    params = message["params"]
                    if message["cmd"] == "subscribe":
                        channel = params["channels"][0]
                        if channel in (PRIMARY, FAST):
                            next_sid += 1
                            seq[next_sid] = 0
                            sids[channel] = next_sid
                            ws.send(json.dumps({"type": "subscribed", "id": message["id"],
                                                "msg": {"channel": channel, "sid": next_sid}}))
                    elif message["cmd"] == "unsubscribe":
                        if sids.get(FAST) in params["sids"]:
                            scoped.append(FAST)
                            sid = sids.pop(FAST)
                            ws.send(json.dumps({"type": "unsubscribed", "id": message["id"], "sid": sid}))
                    elif message["cmd"] == "update_subscription":
                        sid = params["sid"]
                        channel = next((name for name, value in sids.items() if value == sid), None)
                        if channel:
                            seq[sid] += 1
                            ws.send(json.dumps({"type": channel + "_indexlist", "id": message["id"],
                                                "sid": sid, "seq": seq[sid], "msg": {"index_ids": ["BRTI"]}}))
                except TimeoutError:
                    pass
                except ConnectionClosed:
                    return
                for channel, sid in sids.items():
                    if channel == FAST and not scoped:
                        continue
                    source = int(time() * 1000)
                    seq[sid] += 1
                    data = {"index_id": "BRTI", "source_ts_ms": source, "value_usd": "50000"}
                    if channel == PRIMARY:
                        data["data"] = json.dumps({"id": "BRTI", "type": "value",
                                                   "time": source, "value": "50000"})
                    try:
                        ws.send(json.dumps({"type": channel, "sid": sid, "seq": seq[sid], "msg": data}))
                    except ConnectionClosed:
                        return

        with serve(handle, "127.0.0.1", 0) as server:
            serving = Thread(target=server.serve_forever, daemon=True)
            serving.start()
            endpoint = f"ws://127.0.0.1:{server.socket.getsockname()[1]}"
            stream = KalshiStream("fixture", key_pem(Ed25519PrivateKey.generate()), reference=True,
                                  fast_reference=True, dial=lambda _url, **opts: connect(endpoint, **opts))
            stream.reference_watchdog = ReferenceWatchdog(grace=.4, stall=.25, base_retry=.4,
                                                          max_retry=2, jitter=lambda: 0)
            worker = Thread(target=stream.run, daemon=True)
            worker.start()
            try:
                deadline = monotonic() + 10
                while monotonic() < deadline:
                    rows = stream.reference_diagnostics("BRTI", datetime.now(timezone.utc))
                    if scoped and len(rows) == 2 and all(row["Status"] == "Live" for row in rows):
                        break
                    sleep(.05)
                else:
                    self.fail("Local WebSocket did not recover both reference channels")
                self.assertEqual(accepted, [True, True])
                self.assertEqual(scoped, [FAST])
                self.assertEqual(rows[0]["Socket reconnects"], 1)
                self.assertTrue(all(row["Sequence recoveries"] == 0 for row in rows))
            finally:
                stream.stop.set()
                worker.join(timeout=3)
                server.shutdown()
                serving.join(timeout=3)


class OperatorReliabilityTests(TestCase):
    def test_short_soak_and_backup_emit_private_restorable_artifacts(self):
        import json
        from pathlib import Path
        import tarfile
        from tempfile import TemporaryDirectory

        from atlas_jsonl_backup import backup
        from atlas_reliability_soak import run_soak
        from oracle_jsonl import Journal

        market = Mock()
        market.view.return_value = {"status": "Live", "contract": None}
        market.reference_ticks.return_value = []
        market.reference_diagnostics.return_value = [
            {"Channel": PRIMARY, "Status": "Stale data", "Latest receipt lag (ms)": 1200,
             "Socket reconnects": 2, "Recovery attempts": 4},
            {"Channel": FAST, "Status": "Live", "Recovery attempts": 1},
        ]
        with TemporaryDirectory() as temporary:
            root, destination = (Path(temporary) / name for name in ("ledger", "backups"))
            root.mkdir(mode=0o700)
            destination.mkdir(mode=0o700)
            Journal(root / "predictions.jsonl").put("fixture", {"kind": "fixture"})
            report = run_soak(market, root, duration=.06, interval=.02)
            self.assertEqual(report["assets"]["BTC"]["forecast_available_fraction"], 0)
            self.assertEqual(report["assets"]["BTC"]["fast_live_fraction"], 1)
            self.assertEqual(report["assets"]["BTC"]["reference_lag_ms"]["median"], 1200)
            archive = backup(root, destination)
            self.assertEqual(archive.stat().st_mode & 0o777, 0o600)
            with tarfile.open(archive, "r:gz") as saved:
                self.assertEqual(json.load(saved.extractfile("predictions.jsonl"))["id"], "fixture")
                summary = next(name for name in saved.getnames() if name.endswith("-summary.json"))
                self.assertIn("rss_growth_bytes", json.load(saved.extractfile(summary)))
