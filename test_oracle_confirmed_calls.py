from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from oracle_contract_data import Terms
from oracle_confirmed_calls import ConfirmedCalls, evidence, fee_estimate


class ConfirmedTest(TestCase):
    def setUp(self):
        self.open = datetime(2026, 12, 13, tzinfo=timezone.utc)
        self.close = self.open + timedelta(minutes=15)
        self.terms = Terms("BTC", "KXBTC15M-TEST", self.open, self.close, Decimal("50000"), "BRTI", 2)
        self.now = self.open + timedelta(minutes=2)

    def inputs(self, at, p=.80, ask=.60, flow=None):
        estimate = {"probability_yes": p, "simulation": {"probability_yes": p},
                    "source_ms": at.timestamp() * 1000, "reference_momentum": .001 if p >= .5 else -.001}
        quote = {"contract": {"ticker": self.terms.ticker}, "status": "Live",
                 "event": {"source": at.timestamp(), "received": at.timestamp()},
                 "yes_bid": ask - .02, "yes_ask": ask, "no_bid": .18, "no_ask": .20}
        if flow is not None:
            quote["research_book"] = {"signed_trade_volume_5s": flow, "flow_as_of": at.timestamp(), "trade_age": 1}
        return estimate, quote

    def emit(self, book, second, p=.80, ask=.60, flow=None, stale=False):
        at = self.now + timedelta(seconds=second)
        estimate, quote = self.inputs(at, p, ask, flow)
        if stale:
            quote["event"]["source"] -= 10
        book.clock = lambda: at
        with patch("oracle_confirmed_calls.live_forecast", return_value=estimate):
            book.observe(self.terms, [], quote, at)

    def test_confirmation_then_immutable_on_reversal_and_restart(self):
        with TemporaryDirectory() as root:
            book = ConfirmedCalls(Path(root))
            for i in range(10):
                self.emit(book, i)
            self.assertEqual(book.calls.values(), [])
            self.emit(book, 10)
            row, = book.calls.values()
            self.assertEqual(row["pick"], "YES")
            self.assertEqual(row["confirmation_seconds"], 10)
            book = ConfirmedCalls(Path(root))
            for i in range(11, 26):
                self.emit(book, i, p=.12)
            self.assertEqual(book.calls.values(), [row])
            now = self.close + timedelta(seconds=2)
            outcome = {"source": "Kalshi finalized market REST", "close": self.close.isoformat(),
                       "settled_at": now.isoformat(), "result": "no"}
            scored, = book.history({self.terms.ticker: outcome}, now)
            self.assertIs(scored["correct"], False)
            self.assertAlmostEqual(scored["paper_pnl"], -.62)

    def test_stale_flow_and_gap_reset_confirmation(self):
        with TemporaryDirectory() as root:
            book = ConfirmedCalls(Path(root))
            for i in range(9):
                self.emit(book, i)
            self.emit(book, 9, stale=True)
            for i in range(10, 19):
                self.emit(book, i)
            self.emit(book, 19, flow=-10)
            for i in range(20, 29):
                self.emit(book, i)
            for i in range(35, 44):
                self.emit(book, i)
            self.assertFalse(book.calls.values())
            self.emit(book, 44)
            self.emit(book, 45)
            self.assertEqual(len(book.calls.values()), 1)

    def test_no_forced_call_and_fee_edge(self):
        with TemporaryDirectory() as root:
            book = ConfirmedCalls(Path(root))
            for i in range(12):
                self.emit(book, i, p=.65, ask=.64)
            self.assertFalse(book.calls.values())
            row, = book.history({}, self.close)
            self.assertEqual(row["pick"], "NO TRADE")
            self.assertIsNone(row["correct"])
            self.assertEqual(fee_estimate(.60), .02)

    def test_disagreement_and_ticker_mismatch(self):
        estimate, quote = self.inputs(self.now)
        estimate["simulation"]["probability_yes"] = .4
        self.assertIsNone(evidence(self.terms, estimate, quote, self.now))
        estimate, quote = self.inputs(self.now)
        quote["contract"]["ticker"] = "different"
        self.assertIsNone(evidence(self.terms, estimate, quote, self.now))

    def test_momentum_veto_unless_pre_reversal_setup(self):
        estimate, quote = self.inputs(self.now, p=.80)
        estimate["reference_momentum"] = -.002
        self.assertIsNone(evidence(self.terms, estimate, quote, self.now))
        estimate["pre_reversal"] = {"score": .82, "target_side": "YES", "early_warning": True}
        row = evidence(self.terms, estimate, quote, self.now)
        self.assertIsNotNone(row)
        self.assertTrue(row["reversal_aware"])
        self.assertEqual(row["pick"], "YES")

    def test_conformal_and_meta_label_are_recorded_on_eligible_calls(self):
        estimate, quote = self.inputs(self.now)
        row = evidence(self.terms, estimate, quote, self.now)
        self.assertGreaterEqual(row["meta_label"], .62)
        self.assertLessEqual(row["conformal_nonconformity"], .42)
        self.assertFalse(row["reversal_aware"])

    def test_duplicate_source_does_not_confirm(self):
        with TemporaryDirectory() as root:
            book = ConfirmedCalls(Path(root))
            for _ in range(20):
                self.emit(book, 0)
            self.assertFalse(book.calls.values())

    def test_confirmation_history_ui(self):
        from streamlit.testing.v1 import AppTest
        app = AppTest.from_string("""
from oracle_confirmed_ui import confirmed_history
confirmed_history([{"ticker":"TEST","close":"2026-12-13T00:15:00+00:00","pick":"YES",
                    "confidence":.8,"entry_ask":.6,"fee_estimate":.02,"edge_estimate":.18,
                    "correct":True,"kalshi_result":"YES","paper_pnl":.38}])
""").run()
        self.assertFalse(app.exception)
        self.assertEqual(app.metric[1].value, "100.0%")

    def test_cutoff_and_durable_settlement_resolution(self):
        from oracle_contract_service import ContractArchive
        from test_oracle_contract import market
        with TemporaryDirectory() as root:
            archive = ContractArchive(root)
            book = archive.confirmed_calls
            self.terms = Terms("BTC", "KXBTC15M-FIXTURE", self.open, self.close, Decimal("50000"), "BRTI", 2)
            for i in range(11):
                self.emit(book, i)
            now = self.close + timedelta(minutes=1)
            final = {**market(self.open), "target": "50000", "result": "yes",
                     "settled_at": now.isoformat(), "settlement_index": "50001",
                     "source": "Kalshi finalized market REST"}
            archive.resolve(now, lambda ticker: final)
            row, = book.history(archive.settled(), now)
            self.assertIs(row["correct"], True)
            self.assertAlmostEqual(row["paper_pnl"], .38)
