from datetime import datetime, timedelta, timezone
from decimal import Decimal
from http.server import ThreadingHTTPServer
import importlib
import io
import json
import math
import sys
from threading import Event, Thread
from types import SimpleNamespace
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from atlas_hq_api import (ASSETS, FRESH_WINDOW_SECONDS, SNAPSHOT_TTL_MS, SnapshotStore, confirmed_gates, enrich,
                          kalshi_fee, make_handler, net_ev, quarter_kelly, sampler, wire_snapshot)
from atlas_scheduled import fee
from live_data import SERIES
from oracle_contract_data import INDICES, Terms
from oracle_quant_adapter import live_forecast, settlement_call


class AtlasHQTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.
        self.store = SnapshotStore(lambda:self.now)
        self.token = "demo-for-testing-not-a-real-service-token"
        self.server = ThreadingHTTPServer(("127.0.0.1",0),make_handler(self.store,self.token))
        self.worker = Thread(target=self.server.serve_forever, daemon=True)
        self.worker.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.worker.join,2)
        self.addCleanup(self.server.shutdown)

    def request(self,path,token=True,method="GET"):
        req=Request("http://127.0.0.1:"+str(self.server.server_port)+path,method=method)
        if token:req.add_header("Authorization","Bearer "+self.token)
        try:r=urlopen(req,timeout=2)
        except HTTPError as e:r=e
        with r:return r.status,r.headers,r.read()

    def test_auth_and_read_only(self):
        self.assertEqual(json.loads(self.request("/healthz",False)[2]),{"status":"ok"})
        self.assertEqual(self.request("/v1/status",False)[0],401)
        self.assertEqual(self.request("/v1/oracle?asset=BTC",False)[0],401)
        url="http://127.0.0.1:"+str(self.server.server_port)+"/v1/status"
        with urlopen(Request(url,headers={"X-Atlas-HQ-Service-Token":self.token}),timeout=2) as response:
            self.assertEqual(response.status,200)
        self.assertEqual(self.request("/v1/status",True)[0],200)

        status,headers,body=self.request("/v1/status")
        self.assertEqual(status,200)
        self.assertEqual(headers["Cache-Control"],"private, no-store")
        self.assertTrue(json.loads(body)["read_only"])
        self.assertEqual(self.request("/v1/oracle?asset=BTC",True,"POST")[0],405)
        self.assertEqual(self.request("/v1/oracle?asset=invalid")[0],400)

    def test_snapshot_and_independent_freshness(self):
        now=datetime.fromtimestamp(100,timezone.utc)
        term=SimpleNamespace(opened=datetime.fromtimestamp(80,timezone.utc),as_record=lambda:{"index":"BRTI"})
        body=wire_snapshot("BTC",term,[{"source_ms":99000,"price":45000}],{"probability_yes":.63},now)
        self.store.put("BTC",body)
        live=json.loads(self.request("/v1/oracle?asset=BTC")[2])
        self.assertEqual(live["index"]["status"],"fresh")
        self.assertEqual(live["experimental"]["yes"],.63)
        self.now=105.
        still_fresh=json.loads(self.request("/v1/oracle?asset=BTC")[2])
        self.assertEqual(still_fresh["index"]["status"],"fresh")
        self.assertEqual(still_fresh["index"]["value"],45000)
        self.assertEqual(still_fresh["experimental"]["yes"],.63)
        self.now=110.1
        stale=json.loads(self.request("/v1/oracle?asset=BTC")[2])
        self.assertEqual(stale["index"]["status"],"waiting")
        self.assertIsNone(stale["experimental"]["yes"])
        self.assertIsNone(stale["index"]["value"])
        self.now=100 + SNAPSHOT_TTL_MS / 1000 + 0.1
        self.assertEqual(self.request("/v1/oracle?asset=BTC")[0],503)

    def test_live_index_freshness_window_is_ten_seconds(self):
        self.assertEqual(FRESH_WINDOW_SECONDS, 10)
        term=SimpleNamespace(opened=datetime.fromtimestamp(80,timezone.utc),as_record=lambda:{"index":"BRTI"})
        now=datetime.fromtimestamp(100,timezone.utc)
        five=wire_snapshot("BTC",term,[{"source_ms":95000,"price":45000}],{"probability_yes":.63},now)
        self.assertEqual(five["index"]["status"],"fresh")
        self.assertEqual(five["index"]["value"],45000)
        self.assertEqual(five["experimental"]["yes"],.63)
        eleven=wire_snapshot("BTC",term,[{"source_ms":89000,"price":45000}],{"probability_yes":.63},now)
        self.assertEqual(eleven["index"]["status"],"waiting")
        self.assertIsNone(eleven["index"]["value"])
        self.assertIsNone(eleven["experimental"]["yes"])
        future=wire_snapshot("BTC",term,[{"source_ms":101000,"price":45000}],{"probability_yes":.63},now)
        self.assertEqual(future["index"]["status"],"waiting")
        self.assertIsNone(future["index"]["value"])
        self.assertEqual(future["index"]["series"],[])

    def test_store_keeps_five_second_ticks_and_rejects_eleven_second_ticks(self):
        body={"observed_at_ms":100000,"index":{"source_ms":95000,"status":"fresh","value":45000},
              "experimental":{"yes":.63,"status":"experimental"}}
        self.store.put("BTC",body)
        visible=self.store.get("BTC")
        self.assertEqual(visible["index"]["status"],"fresh")
        self.assertEqual(visible["index"]["value"],45000)
        self.assertEqual(visible["experimental"]["yes"],.63)
        self.store.put("BTC",{"observed_at_ms":100000,"index":{"source_ms":89000,"status":"fresh","value":45000},
                              "experimental":{"yes":.63,"status":"experimental"}})
        stale=self.store.get("BTC")
        self.assertEqual(stale["index"]["status"],"waiting")
        self.assertIsNone(stale["index"]["value"])
        self.assertIsNone(stale["experimental"]["yes"])
        self.store.put("BTC",{"observed_at_ms":100000,"index":{"source_ms":101000,"status":"fresh","value":45000},
                              "experimental":{"yes":.63,"status":"experimental"}})
        future=self.store.get("BTC")
        self.assertEqual(future["index"]["status"],"waiting")
        self.assertIsNone(future["index"]["value"])

    def test_aborted_client_poll_does_not_raise(self):
        handler_cls=make_handler(self.store,self.token)
        handler=handler_cls.__new__(handler_cls)
        handler.command="GET"
        handler.request_version="HTTP/1.1"
        handler.wfile=io.BytesIO()
        handler.close_connection=False
        sent=[]
        handler.send_response=lambda code: sent.append(code)
        handler.send_header=lambda *_args: None
        handler.end_headers=lambda: None
        handler.wfile.write = lambda _body: (_ for _ in ()).throw(BrokenPipeError())
        handler.reply(200, {"status": "ok"})
        handler.wfile.write = lambda _body: (_ for _ in ()).throw(ConnectionResetError())
        handler.reply(200, {"status": "ok"})
        self.assertEqual(sent, [200, 200])


ASSET_FIXTURES = {
    "BTC": ("BRTI", Decimal("50000"), 2),
    "ETH": ("ETHUSDRTI", Decimal("3200"), 2),
    "SOL": ("SOLUSDRTI", Decimal("140.25"), 4),
    "XRP": ("XRPUSDRTI", Decimal("2.15"), 4),
}


def open_terms(now, asset="BTC"):
    opened = now.replace(minute=now.minute // 15 * 15, second=0, microsecond=0)
    rule_id, target, precision = ASSET_FIXTURES[asset]
    return Terms(asset, f"{SERIES[asset]}-FIXTURE", opened, opened + timedelta(minutes=15),
                 target, INDICES[asset], precision)


def market_row(terms):
    rule_id, _target, precision = ASSET_FIXTURES[terms.asset]
    return {
        "ticker": terms.ticker, "open": terms.opened.isoformat(), "close": terms.closes.isoformat(),
        "floor_strike": float(terms.target), "strike_type": "greater_or_equal",
        "rules": f"If the simple average of the sixty seconds of CF Benchmarks' {rule_id} before close "
                 f"is at least the simple average of the sixty seconds of CF Benchmarks' {rule_id} "
                 "before open, then the market resolves to Yes.",
        "secondary_rules": f"Rounded to the nearest {precision} decimal places.",
    }


def reference_ticks(now, count=60):
    at = now.timestamp()
    return [{"source_ms": int(at * 1000) - (count - 1 - i) * 1000,
             "price": 50000 + i, "window": None, "received": at}
            for i in range(count)]


class KalshiQuoteTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 23, 12, 5, tzinfo=timezone.utc)
        self.terms = open_terms(self.now)
        self.model = wire_snapshot("BTC", self.terms, reference_ticks(self.now),
                                   {"probability_yes": .63, "source_ms": int(self.now.timestamp() * 1000)},
                                   self.now)

    def quote(self, status="Delayed", book_age=4.2, ticker_age=4.2):
        at = self.now.timestamp()
        book = {"source": at - book_age, "received": at - book_age}
        ticker = {"source": at - ticker_age, "received": at - ticker_age}
        newest = ticker if ticker_age <= book_age else book
        return {"contract": {"ticker": self.terms.ticker}, "status": status, "event": book,
                "book_event": book, "ticker_event": ticker if ticker_age is not None else None,
                "yes_bid": .48, "yes_ask": .50, "no_bid": .50, "no_ask": .52,
                **({} if newest is book else {})}

    def test_unchanged_book_survives_after_three_seconds_with_age(self):
        quote = self.quote(status="Delayed", book_age=4.2, ticker_age=4.2)
        enrich(self.model, self.terms, {"source_ms": self.model["index"]["source_ms"], "probability_yes": .63},
               quote, {"state": "YES dominant"}, self.now, settlement_call)
        book = self.model["book"]
        self.assertEqual((book["yes_bid"], book["yes_ask"], book["no_bid"], book["no_ask"]),
                         (.48, .50, .50, .52))
        self.assertGreaterEqual(book["book_age_ms"], 4000)
        self.assertEqual(self.model["experimental"]["yes"], .63)

    def test_fresher_ticker_sets_book_age_while_socket_connected(self):
        quote = self.quote(status="Live", book_age=5.0, ticker_age=.4)
        enrich(self.model, self.terms, {"source_ms": self.model["index"]["source_ms"], "probability_yes": .63},
               quote, {"state": "YES dominant"}, self.now, settlement_call)
        self.assertLess(self.model["book"]["book_age_ms"], 1000)
        self.assertEqual(self.model["book"]["yes_ask"], .50)

    def test_disconnected_socket_drops_the_book(self):
        quote = self.quote(status="Disconnected", book_age=.2, ticker_age=.2)
        enrich(self.model, self.terms, {"source_ms": self.model["index"]["source_ms"], "probability_yes": .63},
               quote, {"state": "YES dominant"}, self.now, settlement_call)
        self.assertNotIn("book", self.model)


class KalshiEdgeTests(unittest.TestCase):
    def test_fee_matches_scheduled_formula_and_user_ceil(self):
        for ask in (.01, .25, .50, .63, .99):
            expected = float(fee(Decimal(str(ask))))
            self.assertEqual(kalshi_fee(ask), expected)
            raw = math.ceil(0.07 * ask * (1 - ask) * 100 - 1e-12) / 100
            self.assertEqual(kalshi_fee(ask), raw)

    def test_net_ev_and_capped_quarter_kelly(self):
        p, yes_ask, no_ask = .70, .50, .52
        fee_yes, fee_no = kalshi_fee(yes_ask), kalshi_fee(no_ask)
        self.assertAlmostEqual(net_ev(p, yes_ask, fee_yes), p - yes_ask - fee_yes)
        self.assertAlmostEqual(net_ev(1 - p, no_ask, fee_no), (1 - p) - no_ask - fee_no)
        cost = yes_ask + fee_yes
        full = (p - cost) / (1 - cost)
        self.assertEqual(quarter_kelly(p, yes_ask, fee_yes), .05)
        self.assertLessEqual(quarter_kelly(p, yes_ask, fee_yes), .05)
        self.assertAlmostEqual(min(.05, .25 * full), .05)
        modest = quarter_kelly(.56, .50, fee_yes)
        self.assertGreater(modest, 0)
        self.assertLess(modest, .05)
        self.assertEqual(quarter_kelly(.40, .50, fee_yes), 0.0)

        now = datetime(2026, 12, 23, 12, 5, tzinfo=timezone.utc)
        terms = open_terms(now)
        model = wire_snapshot("BTC", terms, reference_ticks(now),
                              {"probability_yes": p, "source_ms": int(now.timestamp() * 1000)}, now)
        at = now.timestamp()
        quote = {"contract": {"ticker": terms.ticker}, "status": "Live",
                 "event": {"source": at, "received": at},
                 "yes_bid": .48, "yes_ask": yes_ask, "no_bid": .48, "no_ask": no_ask}
        enrich(model, terms, {"source_ms": model["index"]["source_ms"], "probability_yes": p},
               quote, {"state": "YES dominant"}, now, settlement_call)
        self.assertEqual(model["kelly_cap"], .05)
        self.assertEqual(model["fee_yes"], fee_yes)
        self.assertEqual(model["fee_no"], fee_no)
        self.assertAlmostEqual(model["ev_yes"], p - yes_ask - fee_yes)
        self.assertAlmostEqual(model["ev_no"], (1 - p) - no_ask - fee_no)
        self.assertEqual(model["kelly_yes"], .05)
        self.assertEqual(model["experimental"]["yes"], p)


class SamplerResearchTests(unittest.TestCase):
    def test_oracle_includes_pr82_fields_without_changing_existing_keys(self):
        now = datetime.now(timezone.utc)
        terms = open_terms(now)
        if (terms.closes - now).total_seconds() <= 60:
            self.skipTest("Need the official partial settlement window in the final minute")
        ticks = reference_ticks(now)
        forecast = live_forecast(terms, ticks, now, simulate=True)
        self.assertIsNotNone(forecast.get("probability_yes"))
        at = now.timestamp()
        quote = {"contract": market_row(terms), "status": "Live",
                 "event": {"source": at, "received": at},
                 "book_event": {"source": at - 4.5, "received": at - 4.5},
                 "ticker_event": {"source": at, "received": at},
                 "yes_bid": .48, "yes_ask": .50, "no_bid": .50, "no_ask": .52}

        class Stream:
            def view(self, asset):
                return quote if asset == "BTC" else {"contract": None, "status": "Connecting"}

            def reference_chart_ticks(self, index, sampled):
                return ticks if index == "BRTI" else []

            def micro_view(self, ticker, sampled):
                return None

        store = SnapshotStore()
        stop = Event()
        worker = Thread(target=sampler, args=(Stream(), store, stop), daemon=True)
        worker.start()
        try:
            body = None
            deadline = time.time() + 3
            while time.time() < deadline:
                body = store.get("BTC")
                if body and body.get("experimental", {}).get("yes") is not None:
                    break
                time.sleep(.05)
        finally:
            stop.set()
            worker.join(2)
        self.assertIsNotNone(body)
        for key in ("schema", "mode", "asset", "market", "observed_at_ms", "transport", "index", "experimental"):
            self.assertIn(key, body)
        self.assertEqual(body["experimental"]["yes"], forecast["probability_yes"])
        self.assertIn("pre_reversal", body)
        self.assertIn("bocpd", body)
        self.assertIn("early_warning", body)
        self.assertIn("jump_share", body)
        self.assertIn("lead_lag", body)
        self.assertIsNotNone(body["jump_share"])
        self.assertGreaterEqual(body["jump_share"], 0)
        self.assertLessEqual(body["jump_share"], 1)
        gates = body["confirmed_call"]
        for key in ("meta_label", "conformal_nonconformity", "reversal_aware"):
            self.assertIn(key, gates)
        self.assertEqual(body["book"]["yes_ask"], .50)
        self.assertLess(body["book"]["book_age_ms"], 1500)
        self.assertEqual(body["kelly_cap"], .05)
        self.assertIsNotNone(body["ev_yes"])

        token = "demo-for-testing-not-a-real-service-token"
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(store, token))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            req = Request("http://127.0.0.1:%s/v1/oracle?asset=BTC" % server.server_port)
            req.add_header("Authorization", "Bearer " + token)
            with urlopen(req, timeout=2) as response:
                payload = json.loads(response.read())
        finally:
            server.shutdown()
            server.server_close()
            thread.join(2)
        self.assertEqual(payload["experimental"]["yes"], forecast["probability_yes"])
        self.assertIn("pre_reversal", payload)
        self.assertIn("book_age_ms", payload["book"])
        self.assertEqual(payload["kelly_cap"], .05)
        advisor = payload["advisor"]
        for key in ("locked_call", "locked_at_ms", "action", "reasons", "sit_out_flags",
                    "market_flow", "session_utc_hour", "open_move_pct"):
            self.assertIn(key, advisor)
        self.assertIn(advisor["locked_call"], ("YES", "NO", "SIT_OUT"))
        self.assertIn(advisor["action"], ("ENTER_YES", "ENTER_NO", "WAIT", "SIT_OUT"))
        self.assertIsInstance(advisor["reasons"], list)
        self.assertGreaterEqual(len(advisor["reasons"]), 1)
        self.assertLessEqual(len(advisor["reasons"]), 4)
        for flag in ("chop_box", "flat_open", "thin_session", "wide_spread", "low_volume"):
            self.assertIn(flag, advisor["sit_out_flags"])
            self.assertIsInstance(advisor["sit_out_flags"][flag], bool)
        for key in ("yes_open_mid", "yes_drift_cents", "smart_money", "spread_cents", "volume"):
            self.assertIn(key, advisor["market_flow"])
        self.assertEqual(body["experimental"]["yes"], forecast["probability_yes"])
        self.assertIn("advisor", body)

    def test_sampler_survives_enrichment_failure_and_publishes_snapshot(self):
        now = datetime.now(timezone.utc)
        terms = open_terms(now)
        if (terms.closes - now).total_seconds() <= 60:
            self.skipTest("Need the official partial settlement window in the final minute")
        ticks = reference_ticks(now)
        at = now.timestamp()
        quote = {"contract": market_row(terms), "status": "Live",
                 "event": {"source": at, "received": at},
                 "book_event": {"source": at - 4.5, "received": at - 4.5},
                 "ticker_event": {"source": at, "received": at},
                 "yes_bid": .48, "yes_ask": .50, "no_bid": .50, "no_ask": .52}

        class Stream:
            def view(self, asset):
                return quote if asset == "BTC" else {"contract": None, "status": "Connecting"}

            def reference_chart_ticks(self, index, sampled):
                return ticks if index == "BRTI" else []

            def micro_view(self, ticker, sampled):
                return None

        store = SnapshotStore()
        stop = Event()
        with patch("atlas_hq_api.confirmed_gates", side_effect=RuntimeError("enrichment boom")):
            worker = Thread(target=sampler, args=(Stream(), store, stop), daemon=True)
            worker.start()
            try:
                body = None
                deadline = time.time() + 3
                while time.time() < deadline:
                    body = store.get("BTC")
                    if body and body.get("experimental", {}).get("yes") is not None:
                        break
                    time.sleep(.05)
                self.assertTrue(worker.is_alive())
            finally:
                stop.set()
                worker.join(2)
        self.assertIsNotNone(body)
        self.assertIsNotNone(body["experimental"]["yes"])
        self.assertEqual(body["confirmed_call"]["status"], "abstain")
        self.assertEqual(body["confirmed_call"]["reason"], "Confirmed-call gates unavailable")
        self.assertFalse(worker.is_alive())

    def _run_rest_sampler(self, socket_ticks_for):
        now = datetime.now(timezone.utc)
        terms = {asset: open_terms(now, asset) for asset in ASSETS}
        if (terms["BTC"].closes - now).total_seconds() <= 60:
            self.skipTest("Need the official partial settlement window in the final minute")
        quotes = {}
        for asset, term in terms.items():
            at = now.timestamp()
            quotes[asset] = {"contract": market_row(term), "status": "Live",
                             "event": {"source": at, "received": at},
                             "book_event": {"source": at, "received": at},
                             "ticker_event": {"source": at, "received": at},
                             "yes_bid": .48, "yes_ask": .50, "no_bid": .50, "no_ask": .52}

        class Stream:
            def view(self, asset):
                return quotes[asset]

            def reference_chart_ticks(self, index, sampled):
                return socket_ticks_for(index, sampled)

            def micro_view(self, ticker, sampled):
                return None

        class Rest:
            def __init__(self):
                self.calls = []

            def view(self, index_id="BRTI"):
                self.calls.append(index_id)
                sampled = time.time()
                price = float(ASSET_FIXTURES[next(asset for asset, term in terms.items()
                                                  if term.index == index_id)][1])
                ticks = [{"source_ms": int(sampled * 1000) - (59 - i) * 1000,
                          "price": price, "window": None, "received": sampled,
                          "transport": "CF Benchmarks REST"}
                         for i in range(60)]
                return ticks, "REST returned a fresh official tick"

        store = SnapshotStore()
        stop = Event()
        rest = Rest()
        worker = Thread(target=sampler, args=(Stream(), store, stop, rest), daemon=True)
        worker.start()
        bodies = {}
        try:
            deadline = time.time() + 4
            while time.time() < deadline:
                bodies = {asset: store.get(asset) for asset in ASSETS}
                if all(body and body.get("index", {}).get("status") == "fresh"
                       and body.get("transport") == "rest" for body in bodies.values()):
                    break
                time.sleep(.05)
        finally:
            stop.set()
            worker.join(2)
        return terms, rest, bodies

    def test_sampler_uses_rest_backup_for_all_assets_when_socket_ticks_are_missing(self):
        terms, rest, bodies = self._run_rest_sampler(lambda index, sampled: [])
        self.assertEqual(set(rest.calls), {term.index for term in terms.values()})
        for asset in ASSETS:
            body = bodies[asset]
            self.assertIsNotNone(body, asset)
            self.assertEqual(body["index"]["status"], "fresh", asset)
            self.assertEqual(body["transport"], "rest", asset)
            self.assertIsNotNone(body["index"]["value"], asset)

    def test_sampler_uses_rest_backup_when_socket_ticks_are_stale(self):
        def stale(index, sampled):
            asset = next(name for name, official in INDICES.items() if official == index)
            price = float(ASSET_FIXTURES[asset][1])
            at = sampled.timestamp() - 5
            return [{"source_ms": int(at * 1000) - (59 - i) * 1000,
                     "price": price, "window": None, "received": at}
                    for i in range(60)]

        terms, rest, bodies = self._run_rest_sampler(stale)
        self.assertTrue({"ETHUSD_RTI", "SOLUSD_RTI", "XRPUSD_RTI"} <= set(rest.calls))
        self.assertIn("BRTI", rest.calls)
        for asset in ("ETH", "SOL", "XRP"):
            body = bodies[asset]
            self.assertIsNotNone(body, asset)
            self.assertEqual(body["index"]["status"], "fresh", asset)
            self.assertEqual(body["transport"], "rest", asset)


class ConfirmedCallsImportTests(unittest.TestCase):
    def test_confirmed_calls_and_gates_work_when_psycopg_is_blocked(self):
        blocked = {"psycopg": None}
        drop = [name for name in list(sys.modules)
                if name in {"oracle_confirmed_calls", "oracle_sql_archive", "oracle_quota"}
                or name == "psycopg" or name.startswith("psycopg.")]
        saved = {name: sys.modules[name] for name in drop if name in sys.modules}
        try:
            for name in drop:
                sys.modules.pop(name, None)
            with patch.dict(sys.modules, blocked):
                confirmed = importlib.import_module("oracle_confirmed_calls")
                confirmed = importlib.reload(confirmed)
                self.assertTrue(callable(confirmed.conformal_nonconformity))
                self.assertTrue(callable(confirmed.evaluate_evidence))
                self.assertTrue(callable(confirmed.meta_label))
                self.assertTrue(callable(confirmed.reversal_setup))
                now = datetime(2026, 12, 23, 12, 5, tzinfo=timezone.utc)
                terms = open_terms(now)
                at = now.timestamp()
                research = {"probability_yes": .80, "simulation": {"probability_yes": .80},
                            "source_ms": at * 1000, "reference_momentum": .001}
                quote = {"contract": {"ticker": terms.ticker}, "status": "Live",
                         "event": {"source": at, "received": at},
                         "yes_bid": .58, "yes_ask": .60, "no_bid": .38, "no_ask": .40}
                gates = confirmed_gates(terms, research, quote, {}, now)
                self.assertIn(gates["status"], ("eligible", "abstain"))
                self.assertIn("meta_label", gates)
                self.assertIn("conformal_nonconformity", gates)
                self.assertIn("reversal_aware", gates)
                self.assertNotEqual(gates.get("reason"), "Confirmed-call gates unavailable")
        finally:
            for name in list(sys.modules):
                if (name in {"oracle_confirmed_calls", "oracle_sql_archive", "oracle_quota"}
                        or name == "psycopg" or name.startswith("psycopg.")):
                    sys.modules.pop(name, None)
            sys.modules.update(saved)
            if "oracle_confirmed_calls" not in sys.modules:
                importlib.import_module("oracle_confirmed_calls")
