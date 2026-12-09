"""Exercise the supplied audit against known synthetic scoring outcomes."""

from datetime import datetime, timedelta, timezone
from unittest import TestCase

from atlas_probability_audit import audit


class ProbabilityAuditTests(TestCase):
    def test_paired_metrics_and_intervals_use_matching_contracts(self):
        time = datetime(2026, 12, 8, tzinfo=timezone.utc)
        rows = []
        for i in range(24):
            close = time + timedelta(minutes=15 * i)
            rows.append({"ticker": f"KXBTC15M-FIXTURE-{i}", "asset": "BTC", "checkpoint_minutes": ".5",
                         "model_version": "fixture", "issued_at": (close - timedelta(seconds=30)).isoformat(),
                         "close_at": close.isoformat(), "settled_at": (close + timedelta(seconds=3)).isoformat(),
                         "probability_yes": ".8", "result": "yes", "market_midpoint": ".5",
                         "reference_price": "101", "target": "100"})
        output = audit([*rows, rows[-1]])
        self.assertEqual(output["accepted"], 24)
        self.assertEqual(output["excluded"], {"duplicate checkpoint": 1})
        group, = output["groups"]
        self.assertAlmostEqual(group["paired_brier_difference"], -.21)
        self.assertEqual(group["index_matched"]["accuracy"], 1)
        self.assertEqual(set(group["paired_brier_ci_95"]), {"contract", "time_block"})


class PredictionHistoryExportTests(TestCase):
    def test_settled_prediction_exports_valid_audit_csv(self):
        import csv
        from io import StringIO
        from unittest.mock import patch

        import pandas as pd

        from oracle_performance import contract_rows_frame, render_contract_performance

        ticker = "KXBTC15M-FIXTURE"
        close = datetime(2026, 12, 9, 4, 45, tzinfo=timezone.utc)
        settled = close + timedelta(seconds=3)
        forecast = {
            "asset": "BTC", "ticker": ticker, "id": "fixture", "checkpoint": 5,
            "model_version": "fixture", "as_of": (close - timedelta(minutes=5)).isoformat(),
            "close": close.isoformat(), "probability_yes": .8, "market_midpoint": .6,
            "reference_price": 101, "target": 100,
        }
        outcomes = {
            ticker: {"result": "yes", "settlement_index": 101, "settled_at": settled.isoformat()},
        }
        now = pd.Timestamp(settled)
        for model_group, slug in (("Experimental math", "experimental-math"), ("Validated ML", "validated-ml")):
            with self.subTest(group=model_group), patch("oracle_performance.st") as ui:
                ui.selectbox.return_value = "All"
                ui.text_input.return_value = ""
                frame = contract_rows_frame(
                    [forecast], outcomes, "BTC", now, experimental=model_group == "Experimental math",
                )
                render_contract_performance(frame, "BTC", now, group=model_group, view="Prediction History")
                matching, verified = ui.download_button.call_args_list
                self.assertEqual(matching.args[2], f"oracle-BTC-{slug}.csv")
                self.assertEqual(verified.args[2], f"oracle-BTC-{slug}-audit.csv")
                rows = list(csv.DictReader(StringIO(verified.args[1])))
                self.assertEqual(rows[0]["result"], "yes")
                self.assertEqual(audit(rows)["accepted"], 1)
