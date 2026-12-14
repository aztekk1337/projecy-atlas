from datetime import datetime, timedelta, timezone
from decimal import Decimal
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from oracle_contract_data import Terms
from oracle_confirmed_calls import evaluate_evidence, ConfirmedCalls
from oracle_decision_log import DecisionLog
from oracle_scalp_research import ScalpResearch, score_scalps, exit_reason


class ScalpTests(TestCase):
    def setUp(self):
        self.open = datetime(2026, 12, 13, tzinfo=timezone.utc)
        self.close = self.open + timedelta(minutes=15)
        self.terms = Terms("BTC", "KXBTC15M-TEST", self.open, self.close, Decimal("50000"), "BRTI", 2)
        self.now = self.close - timedelta(seconds=250)

    def inputs(self, now, p=.80, ask=.60, bid=.58):
        at = now.timestamp()
        return ({"probability_yes": p, "simulation": {"probability_yes": p}, "source_ms": at*1000,
                 "reference_momentum": .01 if p > .5 else -.01},
                {"contract": {"ticker": self.terms.ticker}, "status": "Live",
                 "event": {"source": at, "received": at}, "yes_ask": ask, "yes_bid": bid})

    def emit(self, book, s, p=.80, ask=.60, bid=.58, stale=False):
        now = self.now + timedelta(seconds=s)
        forecast, quote = self.inputs(now, p, ask, bid)
        if stale:
            quote["event"]["source"] -= 10
        book.clock = lambda: now
        with patch("oracle_scalp_research.live_forecast", return_value=forecast):
            book.observe(self.terms, [], quote, now)

    def test_reasons_separate_model_edge_and_stale(self):
        f, q = self.inputs(self.now)
        self.assertEqual(evaluate_evidence(self.terms, f, q, self.now)[1], "Eligible")
        f["simulation"]["probability_yes"] = .30
        self.assertEqual(evaluate_evidence(self.terms, f, q, self.now)[1], "Models disagree on direction")
        f["simulation"]["probability_yes"] = .64
        self.assertEqual(evaluate_evidence(self.terms, f, q, self.now)[1], "Dual-model confidence below 65%")
        f["simulation"]["probability_yes"] = .80
        q["yes_bid"], q["yes_ask"] = .77, .78
        self.assertEqual(evaluate_evidence(self.terms, f, q, self.now)[1], "Insufficient edge after fees")
        q["event"]["source"] -= 5
        self.assertEqual(evaluate_evidence(self.terms, f, q, self.now)[1], "Quote stale or timing invalid")

    def test_strict_returns_real_reason_and_minute_queue(self):
        with TemporaryDirectory() as root:
            book = ConfirmedCalls(root)
            f, q = self.inputs(self.now)
            self.assertEqual(book.observe(self.terms, [], q, self.now), "Outside strict entry window")
            log = DecisionLog(root)
            log.sample(self.terms.ticker, self.now, "Outside strict entry window")
            log.sample(self.terms.ticker, self.now, "Outside strict entry window")
            log.sample(self.terms.ticker, self.now + timedelta(minutes=1), "Quote stale")
            row = log.pending.get_nowait()
            self.assertEqual(row["counts"], {"Outside strict entry window": 2})

    def test_entry_take_profit_restart_and_one_per_contract(self):
        with TemporaryDirectory() as root:
            book = ScalpResearch(root)
            for s in range(5):
                self.emit(book, s)
            self.assertFalse(book.entries.values())
            self.emit(book, 5)
            self.assertEqual(len(book.entries.values()), 1)
            self.emit(book, 6, ask=.86, bid=.85, stale=True)
            self.assertFalse(book.exits.values())
            # Restart resumes the existing simulated position.
            book = ScalpResearch(root)
            self.emit(book, 7, ask=.86, bid=.85)
            self.assertEqual(book.exits.values()[0]["reason"], "take profit")
            for s in range(8, 20):
                self.emit(book, s)
            self.assertEqual(len(book.entries.values()), 1)
            rows = score_scalps(book.entries.values(), {r["ticker"]:r for r in book.exits.values()}, {}, self.close)
            self.assertGreater(rows[0]["paper_pnl"], 0)

    def test_gap_and_stale_reset_streak_and_settlement(self):
        with TemporaryDirectory() as root:
            book = ScalpResearch(root)
            for s in range(5):
                self.emit(book, s)
            self.emit(book, 5, stale=True)
            for s in range(6, 11):
                self.emit(book, s)
            self.assertFalse(book.entries.values())
            self.emit(book, 11)
            result = {"source": "Kalshi finalized market REST", "close": self.close.isoformat(),
                      "settled_at": (self.close+timedelta(seconds=1)).isoformat(), "result": "yes"}
            rows = score_scalps(book.entries.values(), {}, {self.terms.ticker:result}, self.close+timedelta(seconds=2))
            self.assertAlmostEqual(rows[0]["paper_pnl"], .38)
            self.assertEqual(rows[0]["exit_reason"], "official settlement")

    def test_exit_rules(self):
        self.assertEqual(exit_reason(.25, .25, 100, False), "take profit")
        self.assertEqual(exit_reason(-.21, 0, 100, False), "stop loss")
        self.assertEqual(exit_reason(.04, .18, 100, False), "trailing profit protection")
        self.assertEqual(exit_reason(.02, .05, 100, True), "sustained reversal")
        self.assertEqual(exit_reason(.02, .05, 30, False), "pre-close exit")
        self.assertIsNone(exit_reason(.02, .05, 100, False))
