from datetime import datetime, timedelta, timezone
import unittest
from oracle_verification import ledger_checks, contract_checks


class VerificationTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 13, tzinfo=timezone.utc)

    def test_connection_is_not_collection(self):
        checks = ledger_checks([], [], self.now)
        self.assertEqual([row["Status"] for row in checks], ["PASS", "WAITING", "WAITING", "WAITING"])

    def test_fresh_heartbeat_and_forecasts(self):
        worker = {"worker_id": "worker", "heartbeat_at": self.now - timedelta(seconds=15)}
        activity = [{"last_prediction": self.now, "last_resolution": self.now}]
        self.assertTrue(all(row["Status"] == "PASS" for row in ledger_checks([worker], activity, self.now)))
        self.assertEqual(ledger_checks([worker], activity, self.now, "other")[1]["Status"], "WAITING")

    def test_stale_and_future_heartbeat(self):
        for age in (91, -1):
            worker = {"worker_id": "worker", "heartbeat_at": self.now - timedelta(seconds=age)}
            self.assertEqual(ledger_checks([worker], [], self.now)[1]["Status"], "WAITING")

    def test_kalshi_waits_for_official_result(self):
        call = {"pick": "YES", "close": (self.now - timedelta(minutes=40)).isoformat(), "kalshi_result": None}
        self.assertEqual(contract_checks([call], self.now)[1]["Status"], "REVIEW")
        self.assertEqual(contract_checks([{**call, "kalshi_result": "NO"}], self.now)[1]["Status"], "PASS")
        self.assertEqual(contract_checks([], self.now)[1]["Status"], "WAITING")

if __name__ == "__main__":
    unittest.main()
