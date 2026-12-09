"""Exercise collector-owned Quant records without licensed or live fixture data."""

from datetime import timedelta
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from oracle_contract_data import official_terms
from oracle_contract_service import ContractArchive, ContractWorker
from oracle_jsonl import utc_now
from oracle_quant_capture import QuantArchive, paired_quotes
from oracle_quant_candidates import block_bootstrap, garch_variance, kalman_level
from oracle_quant_evaluation import settlement_report
from oracle_quant_math import gaussian, probability_sensitivity
from test_oracle_contract import market


class QuantIntegrationTests(TestCase):
    def test_worker_deduplicates_and_resolves_shadow_without_issuing_production_forecast(self):
        row = market(utc_now())
        terms = official_terms("BTC", row)
        issued = terms.closes - timedelta(minutes=5)
        ticks = [{"source_ms": int(issued.timestamp() * 1000) - (60 - i) * 1000,
                  "received": issued.timestamp() - (60 - i), "price": 50000 + i % 2}
                 for i in range(61)]
        feed = Mock()
        book = {"source": issued.timestamp() - 1, "received": issued.timestamp() - .5,
                "flow_as_of": issued.timestamp(), "mid": .45, "spread": .02,
                "imbalance_5": .2, "weighted_mid": .454, "bid_depth_5": 60., "ask_depth_5": 40.,
                "observed_ofi_5s": 8.}
        feed.view.side_effect = lambda asset, at: (
            {"contract": row, "status": "Live", "research_book": book} if asset == "BTC" else {}
        )
        benchmark = Mock()
        benchmark.view.return_value = ticks
        with TemporaryDirectory() as root:
            archive, quant = ContractArchive(root), QuantArchive(root)
            worker = ContractWorker(archive, feed, benchmark, quant)
            worker.cycle(issued)
            worker.cycle(issued)
            written, = QuantArchive(root).forecasts.values()
            self.assertEqual(written["checkpoint"], 5)
            self.assertEqual(written["observed_count"], 0)
            self.assertIn("EWMA volatility", written["factors"]["measured"])
            self.assertIn("5-second return", written["factors"]["measured"])
            self.assertEqual(written["multi_signal"]["observed_ofi_5s"], 8.)
            self.assertEqual(written["multi_signal"]["book_received"], book["received"])
            self.assertFalse(archive.forecasts.values())
            resolved = terms.closes + timedelta(seconds=5)
            result = {**row, "target": str(terms.target), "result": "yes", "settled_at": resolved,
                      "settlement_index": "50001", "source": "Kalshi finalized market REST"}
            archive.resolve(resolved, get_settlement=lambda ticker: result, shadow=[written])
            self.assertEqual(archive.settled()[terms.ticker]["result"], "yes")
            report = settlement_report(quant, archive, "BTC", 5, issued)
            self.assertEqual(report["forecasted"], 1)
            self.assertEqual(report["comparisons"]["market_midpoint"]["status"], "insufficient_sample")

    def test_only_matching_exact_quote_horizon_is_used(self):
        base = {"asset": "BTC", "ticker": "short", "close_epoch": 100,
                "yes_bid": .4, "no_bid": .5, "imbalance": .1}
        samples = [{**base, "as_of": second, "champion_probability": .55,
                    "estimate_at": second - .5} for second in (10, 15, 18)]
        samples.append({**samples[0], "ticker": "other", "as_of": 11})
        first, = paired_quotes(samples, "BTC", 5)
        self.assertEqual((first["as_of"], first["future_as_of"]), (10, 15))
        self.assertFalse(list(paired_quotes(samples, "BTC", 1)))

    def test_optional_statistics_and_sensitivity(self):
        self.assertAlmostEqual(garch_variance([0., 0.], .1, .1, .8), .82)
        self.assertEqual(kalman_level([100., 100.], 1., 1.)[0], 100)
        self.assertEqual(block_bootstrap(100, 100, 60, [1, -1] * 30, paths=100)["paths"], 100)
        finite_difference = (gaussian(100.001, 100, 60).probability_yes
                             - gaussian(99.999, 100, 60).probability_yes) / .002
        self.assertAlmostEqual(probability_sensitivity(100, 100, 60), finite_difference)
