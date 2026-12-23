import unittest
from datetime import datetime, timedelta, timezone

from atlas_fomo import SOURCES, discover
from atlas_hq_fomo import FomoRoutes, MAX_ROWS


class RoutesTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 21, tzinfo=timezone.utc)
        self.t = 0
        self.calls = []
        self.routes = FomoRoutes(self.scan, clock=lambda: self.t, now=lambda: self.now)
        self.fail = False

    def scan(self, watch):
        self.calls.append(watch)
        return discover(watch, read=self.read, clock=lambda: self.now)

    def read(self, url, *, timeout):
        assert timeout == 5
        if self.fail or url.endswith(SOURCES["Trending"]):
            raise OSError("upstream debug detail not for clients")
        return {"data": [{
            "id": "solana_" + "A" * 32,
            "relationships": {"base_token":{"data":{"id":"solana_" + "B" * 32}},
                              "dex":{"data":{"id":"pumpswap"}}},
            "attributes": {
                "address":"A" * 32, "pool_created_at":(self.now - timedelta(minutes=20)).isoformat(),
                "name":"Sample", "base_token_price_usd":"1", "reserve_in_usd":"100000",
                "volume_usd":{"m5":"90000","h1":"120000"}, "price_change_percentage":{"m5":"4"},
                "transactions":{"m5":{"buys":100,"sells":10}}}
        }]}

    def test_partial_dedup_filter_and_cross_filter_cache(self):
        code, payload = self.routes.route("")
        self.assertEqual(code, 200)
        self.assertEqual(payload["status"], "partial")
        self.assertEqual(payload["source_issues"], ["Trending"])
        self.assertEqual(payload["counts"], {"all":1, "pump":1, "candidate":1})
        self.assertEqual(self.routes.route("filter=candidate")[1]["pools"][0]["reason"], "Candidate")
        self.assertEqual(self.calls, [()])
        self.t = 60
        self.routes.route("filter=pump")
        self.assertEqual(self.calls[-1], ("A" * 32,))

    def test_failed_refresh_withholds_previous_results_and_backs_off(self):
        self.routes.route("")
        self.t = 60
        self.fail = True
        code, payload = self.routes.route("")
        self.assertEqual(code, 503)
        self.assertEqual(payload["pools"], [])
        self.assertNotIn("upstream debug", str(payload))
        self.t = 65
        self.routes.route("")
        self.assertEqual(len(self.calls), 2)

    def test_invalid_or_busy_does_not_scan(self):
        for query in ("foo=a", "filter=", "filter=all&filter=pump", "filter" , "q=" + "a" * 70):
            self.assertEqual(self.routes.route(query)[0], 400)
        with self.routes.lock:
            self.assertEqual(self.routes.route("")[1]["status"], "refreshing")
        self.assertEqual(self.calls, [])

    def test_old_observations_hidden_and_payload_bounded(self):
        seed = self.scan(())[0][0]
        self.routes.scan = lambda _: ([dict(seed, id=str(i)) for i in range(MAX_ROWS + 5)], [])
        payload = self.routes.route("")[1]
        self.assertEqual(len(payload["pools"]), MAX_ROWS)
        self.assertEqual(payload["counts"]["all"], MAX_ROWS + 5)
        self.now += timedelta(seconds=91)
        self.assertEqual(self.routes.route("")[0], 503)
        self.assertEqual(self.routes.route("")[1]["pools"], [])
