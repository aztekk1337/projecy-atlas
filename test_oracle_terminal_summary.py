"""Regression coverage for the unified production terminal."""
from datetime import datetime, timezone, timedelta
from unittest import TestCase
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest

from oracle_contract_data import official_terms
from oracle_terminal import benchmark_chart
from oracle_terminal_summary import terminal_overlays, terminal_summary
from test_oracle_contract import market


class TerminalSummaryTests(TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 8, 12, 10, 2, tzinfo=timezone.utc)
        self.market = market(self.now)
        self.terms = official_terms("BTC", self.market)
        at = self.now.timestamp()
        self.quote = {"contract": self.market, "status": "Live",
                      "event": {"source": at - .5, "received": at - .25},
                      "yes_bid": .6, "yes_ask": .61, "no_bid": .39, "no_ask": .4,
                      "volume_observation": {"source": at-.5, "received": at-.25, "volume": 1200}}

    def summary(self, p=.7, confirmed=None):
        return terminal_summary("BTC", self.terms, self.market, {"probability_yes": p},
                                self.quote, {"state": "YES dominant"}, self.now, confirmed)

    def test_locked_call_is_distinct_from_live_reversal_and_quotes(self):
        locked = {"label": "DOWN", "side": "NO", "confidence": .78, "entry": .54, "edge": .2}
        result = self.summary(confirmed=locked)
        self.assertEqual(result["confirmed"]["side"], "NO")
        self.assertEqual(result["live_lean"], "YES")
        self.assertEqual(result["probability_yes"], .7)
        self.assertEqual(result["yes_ask"], .61)
        self.assertEqual(result["volume"], 1200)
        self.assertEqual(result["quote_status"], "Live")

    def test_missing_forecast_and_stale_quote_do_not_invent_values(self):
        self.quote["event"]["source"] -= 10
        value = self.summary(None)
        self.assertIsNone(value["probability_yes"])
        self.assertIsNone(value["yes_ask"])
        self.assertIsNone(value["volume"])
        self.assertNotEqual(value["quote_status"], "Live")
        self.assertNotIn("side", value["confirmed"])

    def test_overlay_keeps_warning_and_flip_but_not_cancelled_transitions(self):
        events = [{"stamp": 100, "event": "warning", "state": "Potential NO-to-YES reversal", "dominant": "NO"},
                  {"stamp": 101, "event": "cancelled", "state": "NO dominant", "dominant": "NO"},
                  {"stamp": 102, "event": "confirmed", "state": "Confirmed forecast flip to YES", "dominant": "YES"}]
        timeline = {"oracle_reversal_timeline": {"ticker": self.terms.ticker, "events": events}}
        with patch("oracle_terminal_summary.st.session_state", timeline):
            result = terminal_overlays(self.terms, {}, {}, self.now, {})
        self.assertEqual([(row["event"], row["side"]) for row in result["reversals"]],
                         [("warning", "YES"), ("confirmed", "YES")])

    def test_chart_with_empty_or_stale_ticks_retains_summary(self):
        with patch("oracle_terminal.chart_component") as component:
            benchmark_chart(self.terms, [], summary=self.summary(None), now=self.now)
            result = component.call_args.kwargs["data"]
            self.assertEqual(result["status"], "Waiting")
            self.assertIsNone(result["price"])
            self.assertEqual(result["bars"], [])
            self.assertIsNotNone(result["summary"])
            at = self.now.timestamp() - 10
            benchmark_chart(self.terms, [{"source_ms": at*1000, "received": at+.1, "price": 50000}],
                            summary=self.summary(None), now=self.now)
            self.assertEqual(component.call_args.kwargs["data"]["status"], "Stale")

    def test_production_calls_one_chart_with_all_fields(self):
        stream = Mock()
        stream.reference_diagnostics.return_value = []
        at = self.now.timestamp()
        stream.reference_chart_ticks.return_value = [
            {"source_ms": int((at - 60 + i - .2)*1000), "received": at-60+i-.1,
             "price": 50000 + (i%3)*1.2} for i in range(61)]
        locked = {"label": "DOWN", "side": "NO", "confidence": .7, "entry": .5, "edge": .03}
        with patch("oracle_contract_ui.utc_now", return_value=self.now), \
             patch("oracle_contract_ui.contract_quote", return_value=self.quote), \
             patch("oracle_contract_ui.reference_connection_status", return_value=(stream, "Live")), \
             patch("oracle_contract_ui.server_opt_in", return_value=False), \
             patch("oracle_confirmed_ui.call_snapshot", return_value=locked), \
             patch("oracle_contract_ui.benchmark_chart") as chart:
            app = AppTest.from_string("from oracle_contract_ui import contract_panel\ncontract_panel('BTC', kalshi_only=True)").run()
        self.assertFalse(list(app.exception))
        self.assertEqual(chart.call_count, 1)
        stream.reference_chart_ticks.assert_called_once_with("BRTI", self.now)
        stream.reference_ticks.assert_not_called()
        summary = chart.call_args.kwargs["summary"]
        self.assertEqual(summary["confirmed"]["side"], "NO")
        self.assertIsNotNone(summary["probability_yes"])
        self.assertEqual(summary["yes_ask"], .61)
        self.assertFalse(any(m.label == "Experimental YES" for m in app.metric))
