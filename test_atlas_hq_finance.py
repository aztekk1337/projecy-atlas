"""Finance route contracts and authenticated HTTP behavior; no upstream network."""
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from threading import Thread
from unittest import TestCase

from atlas_hq_api import SnapshotStore, make_handler
from atlas_hq_finance import FinanceRoutes
from oracle_finance import FinanceFeed, FinanceSeries

NOW = datetime(2026, 12, 21, 10, 3, tzinfo=timezone.utc)
TICKER = "KXSPX15M"
CONTRACT = TICKER + "-26DEC211015"
SERIES = FinanceSeries(TICKER, "S&P fixture", "Indexes and other financials", ("Test source",))
TOKEN = "fixture-only-" + "x" * 64

class FinanceStub:
    def __init__(self):
        self.requests = []
        self.error = ""
        self.observed = NOW

    def catalog(self):
        self.requests.append("catalog")
        return [SERIES], self.error

    def snapshot(self, series):
        self.requests.append("snapshot")
        return [{
            "ticker": CONTRACT, "title": "Test only",
            "open": (NOW-timedelta(minutes=3)).isoformat(), "close": (NOW+timedelta(minutes=12)).isoformat(),
            "observed": self.observed.isoformat(), "yes_bid": .41, "yes_ask": .43,
            "no_bid": .57, "no_ask": .59, "mid": .42,
        }], self.error

    def orderbook(self, series, ticker):
        self.requests.append("book")
        return {"yes_bid_size": 5}, self.error

    def recent_results(self, series):
        self.requests.append("results")
        return [{"Contract": TICKER+"-OLD", "Outcome": "YES", "Closed UTC": NOW-timedelta(minutes=10),
                 "Finalized UTC": NOW-timedelta(minutes=8), "Official value": "5000"}], self.error

class FinanceRouteTests(TestCase):
    def setUp(self):
        self.feed = FinanceStub()
        self.routes = FinanceRoutes(self.feed, clock=lambda:1, now=lambda:NOW)

    def test_catalog_quotes_results_and_book(self):
        status, payload = self.routes.route("")
        self.assertEqual((status, payload["series"][0]["ticker"]), (200, TICKER))
        status, payload = self.routes.route("series="+TICKER)
        self.assertEqual(status, 200)
        self.assertEqual((payload["contracts"][0]["mid"], payload["contracts"][0]["forecast"]), (.42, "Unavailable"))
        self.assertEqual(self.routes.route(f"series={TICKER}&view=results")[1]["results"][0]["outcome"], "YES")
        self.assertEqual(self.routes.route(f"series={TICKER}&view=book&contract={CONTRACT}")[1]["book"], {"yes_bid_size": 5})
        self.assertEqual(self.feed.requests, ["catalog", "snapshot", "results", "book"])

    def test_stale_and_failure_fail_closed(self):
        self.feed.observed -= timedelta(seconds=31)
        status, payload = self.routes.route("series="+TICKER)
        self.assertEqual(status, 200)
        self.assertEqual(payload["contracts"][0]["status"], "Stale")
        self.assertIsNone(payload["contracts"][0]["yes_bid"])
        self.assertIsNone(payload["contracts"][0]["mid"])
        self.feed.error = "Finance fixture disconnected."
        self.assertEqual(self.routes.route(f"series={TICKER}&view=results"), (503, {"error": self.feed.error}))

    def test_malformed_queries_and_contract_validation(self):
        for q in [f"series={TICKER}&series={TICKER}", "series=../../healthz", "view=results", "x=1", "series=",
                  f"series={TICKER}&contract={CONTRACT}", f"series={TICKER}&view=book&contract=KXBTC15M-AAA"]:
            with self.subTest(q=q):
                self.assertEqual(self.routes.route(q)[0], 400)
        self.assertEqual(self.routes.route("series=KXNOTREAL15M")[0], 404)
        self.assertEqual(self.routes.route(f"series={TICKER}&view=book&contract={TICKER}-BAD")[0], 404)
        self.assertNotIn("book", self.feed.requests)

    def test_real_finance_book_parser_uses_minimal_dependencies(self):
        finance = FinanceFeed()
        finance.read = lambda *_a, **_kw: ({"orderbook_fp": {"yes_dollars": [["0.4", "4"]], "no_dollars": [["0.5", "5"]]}}, "")
        book, error = finance.orderbook(SERIES, CONTRACT)
        self.assertEqual(error, "")
        self.assertEqual((book["yes_bid"], book["yes_ask"]), (.4, .5))

    def test_http_authentication_and_no_write(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(SnapshotStore(), TOKEN, self.routes))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with_connection = HTTPConnection("127.0.0.1", server.server_port, timeout=2)
        self.addCleanup(with_connection.close)

        def check(method, headers, expected):
            with_connection.request(method, "/v1/finance", headers=headers)
            response = with_connection.getresponse()
            self.assertEqual(response.status, expected)
            self.assertIn("no-store", response.getheader("Cache-Control"))
            return json.loads(response.read())

        check("GET", {}, 401)
        check("GET", {"X-Atlas-HQ-Service-Token": "wrong"}, 401)
        self.assertFalse(self.feed.requests)
        self.assertEqual(check("GET", {"X-Atlas-HQ-Service-Token": TOKEN}, 200)["series"][0]["ticker"], TICKER)
        check("POST", {"X-Atlas-HQ-Service-Token": TOKEN}, 405)
