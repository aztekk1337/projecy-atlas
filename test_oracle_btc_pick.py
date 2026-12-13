from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pandas as pd

from oracle_btc_pick import BtcPicks, spot_history
from oracle_contract_data import Terms


class BtcPickTest(unittest.TestCase):
    def setUp(self):
        self.opened = datetime(2026, 12, 13, tzinfo=timezone.utc)
        self.close = self.opened + timedelta(minutes=15)
        self.lock = self.close - timedelta(minutes=5)
        self.terms = Terms("BTC", "KXBTC15M-TEST", self.opened, self.close, Decimal("50000"), "BRTI", 2)

    def test_pick_survives_restart_and_resolves_only_on_official_result(self):
        with TemporaryDirectory() as root, patch(
            "oracle_btc_pick.live_forecast", side_effect=[{"probability_yes": .64}, {"probability_yes": .24}]
        ) as forecast:
            path = Path(root)
            archive = BtcPicks(path, clock=lambda: self.lock)
            archive.observe(self.terms, [], self.lock - timedelta(seconds=1))
            archive.observe(self.terms, [], self.lock)
            restarted = BtcPicks(path, clock=lambda: self.lock + timedelta(seconds=1))
            restarted.observe(self.terms, [], self.lock + timedelta(seconds=1))
            self.assertEqual(forecast.call_count, 2)
            now = self.close + timedelta(minutes=2)
            outcome = {"close": self.close.isoformat(), "settled_at": now.isoformat(), "result": "no"}
            row, = restarted.history({self.terms.ticker: outcome}, now)
            self.assertEqual((row["pick"], row["probability_yes"], row["correct"]), ("YES", .64, None))
            outcome["source"] = "Kalshi finalized market REST"
            row, = restarted.history({self.terms.ticker: outcome}, now)
            self.assertIs(row["correct"], False)

    def test_stale_feed_abstains_and_late_write_is_missed(self):
        with TemporaryDirectory() as root:
            path = Path(root)
            archive = BtcPicks(path, clock=lambda: self.lock + timedelta(seconds=15))
            archive.observe(self.terms, [], self.lock + timedelta(seconds=14))
            row, = archive.history({}, self.close)
            self.assertEqual(row["pick"], "Missed lock")
            archive.clock = lambda: self.lock + timedelta(seconds=14)
            archive.observe(self.terms, [], self.lock + timedelta(seconds=14))
            row, = archive.history({}, self.close)
            self.assertEqual(row["pick"], "ABSTAIN")
            self.assertIn("fresh authorized", row["reason"])

    def test_collector_settlement_resolves_when_only_lock_journal_saw_contract(self):
        from oracle_contract_service import ContractArchive
        from test_oracle_contract import market, ticks

        terms = Terms("BTC", "KXBTC15M-FIXTURE", self.opened, self.close, Decimal("50000"), "BRTI", 2)
        with TemporaryDirectory() as root:
            storage = ContractArchive(root)
            storage.btc_picks.clock = lambda: self.lock
            storage.btc_picks.observe(terms, ticks(self.lock), self.lock)
            now = self.close + timedelta(minutes=1)
            final = {**market(self.opened), "target": "50000", "result": "yes",
                     "settled_at": now.isoformat(), "settlement_index": "50001",
                     "source": "Kalshi finalized market REST"}
            storage.resolve(now, lambda ticker: final)
            row, = storage.btc_picks.history(storage.settled(), now)
            self.assertEqual(row["pick"], "YES")
            self.assertIs(row["correct"], True)

    def test_history_renders_finalized_pick(self):
        from streamlit.testing.v1 import AppTest

        app = AppTest.from_string("""
from oracle_jsonl import utc
from oracle_performance import render_btc_picks
render_btc_picks([{
    "open": "2026-12-13T00:00:00+00:00", "close": "2026-12-13T00:15:00+00:00",
    "ticker": "KXBTC15M-TEST", "pick": "YES", "probability_yes": .64, "correct": True,
    "kalshi_result": "YES", "reason": None, "recorded_at": "2026-12-13T00:10:00+00:00",
    "model_version": "fixture", "target": "50000", "id": "fixture:locked-5m",
}], utc("2026-12-13T00:20:00+00:00"))
""").run()
        self.assertFalse(app.exception)
        self.assertEqual(app.metric[0].value, "100.0%")
        self.assertEqual(app.dataframe[0].value.loc[0, "Kalshi result"], "YES")

    def test_spot_history_requires_complete_closed_interval(self):
        index = pd.date_range(self.opened, periods=30, freq="min")
        candles = pd.DataFrame({"Open": 50000, "Close": 50001}, index=index)
        self.assertEqual(spot_history(candles, self.close), {self.close: "UP"})
        self.assertEqual(spot_history(candles.drop(index[3]), self.close), {})
