"""Regression tests for official-index probability generation without storage."""

from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest

from oracle_contract_data import official_terms
from oracle_quant_adapter import live_forecast
from oracle_quant_capture import research_row
from oracle_temporary_research import TemporaryResearch
from test_oracle_contract import market


class LiveResearchTest(TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 8, 12, 10, 2, tzinfo=timezone.utc)
        self.market = market(self.now)
        self.terms = official_terms("BTC", self.market)

    def ticks(self, now):
        latest = int(now.timestamp() * 1000) - 200
        return [{"source_ms": latest - (60 - i) * 1000, "received": (latest - (60 - i) * 1000 + 75) / 1000,
                 "price": 50000 + (i % 3) * 1.2} for i in range(61)]

    def test_official_probabilities_render_without_ledger_and_do_not_copy_quotes(self):
        stream = Mock()
        stream.reference_ticks.return_value = self.ticks(self.now)
        stream.reference_diagnostics.return_value = [{"Channel": "cfbenchmarks_value", "Status": "Live"}]
        quote = {"contract": self.market, "status": "Live", "yes_bid": .95, "yes_ask": .97}
        with patch("oracle_contract_ui.utc_now", return_value=self.now), \
             patch("oracle_contract_ui.contract_quote", return_value=quote), \
             patch("oracle_contract_ui.reference_connection_status", return_value=(stream, "Live")), \
             patch("oracle_contract_ui.archive_path", return_value=None), \
             patch("oracle_contract_ui.server_opt_in", return_value=False), \
             patch("oracle_contract_ui.benchmark_chart"):
            app = AppTest.from_string("from oracle_contract_ui import contract_panel\ncontract_panel('BTC')").run()
        self.assertFalse(list(app.exception))
        metrics = {m.label: m.value for m in app.metric}
        self.assertNotIn("Validated ML YES", metrics)
        self.assertNotEqual(metrics["Experimental YES"], "96.0%")
        self.assertAlmostEqual(sum(float(metrics[f"Experimental {side}"].rstrip("%"))
                                   for side in ("YES", "NO")), 100, places=1)
        self.assertTrue(any("Student-t Monte Carlo" in caption.value for caption in app.caption))

    def test_early_contract_shows_weak_lean_and_fresh_market_comparison(self):
        now = self.terms.closes - timedelta(minutes=14)
        at = now.timestamp()
        quote = {"contract": self.market, "status": "Live", "yes_bid": .52, "yes_ask": .54,
                 "event": {"source": at - .5, "received": at - .25}}
        fixture = ("from oracle_contract_ui import contract_panel\ncontract_panel('BTC')")
        stream = Mock()
        ticks = self.ticks(now)
        ticks[-1]["price"] += 1.2
        stream.reference_ticks.return_value = ticks
        stream.reference_diagnostics.return_value = [{"Channel": "cfbenchmarks_value", "Status": "Live"}]
        with patch("oracle_contract_ui.utc_now", return_value=now), \
             patch("oracle_contract_ui.contract_quote", return_value=quote), \
             patch("oracle_contract_ui.reference_connection_status", return_value=(stream, "Live")), \
             patch("oracle_contract_ui.server_opt_in", return_value=False), \
             patch("oracle_contract_ui.benchmark_chart"):
            app = AppTest.from_string(fixture).run()
            self.assertFalse(list(app.exception))
            yes = float(next(m.value for m in app.metric if m.label == "Experimental YES").rstrip("%"))
            self.assertTrue(50 < yes < 55, yes)
            self.assertTrue(any("Experimental lean · **YES**" in item.value for item in app.markdown))
            self.assertTrue(any("Oracle YES difference" in item.value for item in app.caption))
            quote["event"]["source"] = at - 4
            app.run()
            self.assertFalse(any("Oracle YES difference" in item.value for item in app.caption))

    def test_final_minute_uses_verified_partial_count_and_preserves_abstention(self):
        now = self.terms.closes - timedelta(seconds=15)
        ticks = self.ticks(now)
        self.assertIn("partial settlement", live_forecast(self.terms, ticks, now)["reason"])
        ticks[-1]["window"] = {"window_start_ts_ms": int((self.terms.closes.timestamp() - 60) * 1000),
                               "window_end_ts_exclusive": ticks[-1]["source_ms"] + 1,
                               "window_size": 45, "value": "50000.85"}
        high = live_forecast(self.terms, ticks, now)
        self.assertEqual(high["observed_count"], 45)
        self.assertEqual(high["remaining"], 15)
        ticks[-1]["window"]["value"] = "49999.15"
        low = live_forecast(self.terms, ticks, now)
        self.assertGreater(high["probability_yes"], low["probability_yes"])
        ticks[-1]["window"]["window_size"] = 40
        self.assertIn("boundary", live_forecast(self.terms, ticks, now)["reason"])

    def test_temporary_records_publish_experiment_and_verified_result_once(self):
        research = live_forecast(self.terms, self.ticks(self.now), self.now)
        row = research_row(self.terms, self.now, research)
        settles = self.terms.closes + timedelta(seconds=5)
        official = {**self.market, "target": str(self.terms.target), "result": "yes",
                    "settled_at": settles, "settlement_index": "50001", "source": "Kalshi finalized market REST"}
        sender = Mock(return_value=("sent", 0, "discord-fixture-id"))
        service = TemporaryResearch("https://discord.com/api/webhooks/123/fixture",
                                    fetch=lambda ticker: official, sender=sender, start=False)
        with patch("oracle_temporary_research.utc_now", return_value=self.now):
            self.assertTrue(service.record(row))
            self.assertFalse(service.record(row))
        service.cycle(self.now)
        service.cycle(settles)
        service.cycle(settles)
        self.assertEqual(service.counts("BTC"), (1, 1))
        self.assertEqual(sender.call_count, 2)
        self.assertIn("Official Kalshi YES", sender.call_args.args[1]["description"])
