import base64
from concurrent.futures import Future
from io import BytesIO
import json
import unittest
from urllib.error import HTTPError

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

from oracle_reference_rest import (BenchmarkRest, FRESH_WINDOW_SECONDS, PATH, URL,
                                  latest_url, merge_verified_ticks, parse_latest)


def payload(source=98000, price="45000", index="BRTI", **extras):
    return {"data": {"payload": {"latest_values": {index: {"value": price, "time": source, **extras}}}}}


class RestReferenceTests(unittest.TestCase):
    def setUp(self):
        self.key = ed25519.Ed25519PrivateKey.generate()
        self.pem = self.key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption()).decode()
        self.wall, self.mono = 100., 20.

    def create(self, opener):
        item = BenchmarkRest("fixture", self.pem, opener=opener, clock=lambda: self.wall,
                             monotonic=lambda: self.mono)
        self.addCleanup(item.pool.shutdown)
        return item

    def test_official_signed_path_not_query_and_timestamp_integrity(self):
        def open_test(req, timeout):
            self.assertEqual(req.full_url, URL)
            self.assertEqual(req.get_method(), "GET")
            self.assertLess(timeout, 2)
            headers = {k.lower(): v for k, v in req.header_items()}
            self.key.public_key().verify(base64.b64decode(headers["kalshi-access-signature"]),
                                         ("100000GET" + PATH).encode())
            return BytesIO(json.dumps(payload()).encode())
        status, tick = self.create(open_test)._fetch()
        self.assertEqual(status, 200)
        self.assertEqual((tick["source_ms"], tick["received"], tick["window"]), (98000, 100., None))

    def test_reject_stale_future_repeated_amended_invalid_and_nonsecond(self):
        for x in (payload(89000), payload(101000), payload(98900), payload(price="inf"),
                  payload(repeatOfPreviousValue=True), payload(amendTime=99000), {}, payload(price="0")):
            self.assertIsNone(parse_latest(x, 100))
        self.assertIsNotNone(parse_latest(payload(95000), 100))
        self.assertEqual(FRESH_WINDOW_SECONDS, 10)

    def test_denial_and_rate_limit_back_off(self):
        for code, delay in ((403, 900), (429, 15), (503, 2)):
            def error(*a, **kw):
                raise HTTPError(URL, code, "blocked", {}, None)
            item = self.create(error)
            item.future = Future()
            item.future.set_result(item._fetch())
            rows, status = item.view()
            self.assertEqual(rows, [])
            self.assertIn("REST", status)
            self.assertEqual(item.next, self.mono + delay)
            self.assertIsNone(item.future)

    def test_fresh_tick_served_only_within_freshness_budget(self):
        item = self.create(lambda *a, **kw: BytesIO(b"{}"))
        item.next = 999
        item.ticks.append(parse_latest(payload(), 100.))
        self.assertEqual(len(item.view()[0]), 1)
        self.wall = 105.
        self.assertEqual(len(item.view()[0]), 1)
        self.wall = 109.
        self.assertEqual(item.view()[0], [])

    def test_merge_prefers_socket_keeps_window_and_refuses_mismatch(self):
        tick = parse_latest(payload(), 100.)
        other = parse_latest(payload(99000), 100.)
        socket = {**tick, "window": {"value": "1"}, "transport": "socket"}
        rows, conflict = merge_verified_ticks([socket], [other, tick], 100.)
        self.assertFalse(conflict)
        self.assertEqual(rows, [socket, other])
        self.assertEqual(merge_verified_ticks([socket], [{**tick, "price": 1}], 100.), ([], True))

    def test_parse_latest_accepts_all_oracle_indices_and_five_second_ticks(self):
        prices = {"BRTI": "45000", "ETHUSD_RTI": "3200.5", "SOLUSD_RTI": "140.25", "XRPUSD_RTI": "2.15"}
        for index_id, price in prices.items():
            fresh = parse_latest(payload(95000, price, index_id), 100., index_id)
            self.assertEqual(fresh["price"], float(price))
            self.assertEqual(fresh["source_ms"], 95000)
            self.assertIsNone(parse_latest(payload(89000, price, index_id), 100., index_id))
            compact = index_id.replace("_", "")
            if compact != index_id:
                aliased = parse_latest(payload(98000, price, compact), 100., index_id)
                self.assertEqual(aliased["price"], float(price))
        self.assertIsNone(parse_latest(payload(98000, "3200.5", "ETHUSD_RTI"), 100.))
        self.assertIsNone(parse_latest(payload(), 100., "DOGEUSD_RTI"))

    def test_view_keeps_independent_tick_buffers_and_statuses(self):
        seen = []

        def open_index(req, timeout):
            seen.append(req.full_url)
            if "id=ETHUSD_RTI" in req.full_url:
                return BytesIO(json.dumps(payload(98000, "3200.5", "ETHUSD_RTI")).encode())
            if "id=SOLUSD_RTI" in req.full_url:
                raise HTTPError(req.full_url, 503, "unavailable", {}, None)
            if "id=XRPUSD_RTI" in req.full_url:
                return BytesIO(json.dumps(payload(98000, "2.15", "XRPUSD_RTI")).encode())
            return BytesIO(json.dumps(payload()).encode())

        item = self.create(open_index)
        for index_id in ("ETHUSD_RTI", "SOLUSD_RTI", "XRPUSD_RTI"):
            item.view(index_id)
            poll = item._indices[index_id]
            self.assertIsNotNone(poll.future)
            poll.future.result(timeout=2)
            rows, status = item.view(index_id)
            if index_id == "SOLUSD_RTI":
                self.assertEqual(rows, [])
                self.assertIn("HTTP 503", status)
            else:
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["transport"], "CF Benchmarks REST")
                self.assertEqual(status, "REST returned a fresh official tick")
        self.assertEqual(item.view("ETHUSD_RTI")[0][0]["price"], 3200.5)
        self.assertEqual(item.view("XRPUSD_RTI")[0][0]["price"], 2.15)
        self.assertEqual(item.view("SOLUSD_RTI")[0], [])
        self.assertEqual(item.view()[0], [])
        self.assertTrue(any(url == latest_url("ETHUSD_RTI") for url in seen))
        self.assertTrue(any(url == latest_url("SOLUSD_RTI") for url in seen))
        self.assertTrue(any(url == latest_url("XRPUSD_RTI") for url in seen))
        item._indices["ETHUSD_RTI"].next = 999
        item._indices["XRPUSD_RTI"].next = 999
        self.wall = 109.
        self.assertEqual(item.view("ETHUSD_RTI")[0], [])
        self.assertEqual(item.view("XRPUSD_RTI")[0], [])
