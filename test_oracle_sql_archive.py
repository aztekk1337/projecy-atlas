"""Database tests run only against the isolated CI database."""
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from uuid import uuid4

from oracle_sql_archive import SqlArchive, import_local
from oracle_log import ForecastLog
from oracle_jsonl import Journal
from oracle_contract_service import ContractArchive, archive_path


class SqlSelectionTests(TestCase):
    def test_sql_selected_without_a_local_directory(self):
        root = archive_path({"ATLAS_ORACLE_DATABASE_URL": "dummy"}.get)
        self.assertIsInstance(root, SqlArchive)
        self.assertNotIn("dummy", repr(root))


@skipUnless(os.environ.get("ATLAS_ORACLE_TEST_DATABASE_URL"), "isolated PostgreSQL test database required")
class SqlArchiveTests(TestCase):
    def setUp(self):
        self.dsn = os.environ["ATLAS_ORACLE_TEST_DATABASE_URL"]
        self.log = ForecastLog(self.dsn)
        self.root = SqlArchive(self.dsn)
        self.key = "KXBTC15M-TEST" + uuid4().hex

    def test_immutable_dedup_restart_rollback_and_deadline(self):
        archive = ContractArchive(self.root)
        calls = archive.confirmed_calls.calls
        now = datetime.now(timezone.utc)
        row = {"ticker": self.key, "close": now + timedelta(minutes=10), "pick": "YES"}
        self.assertTrue(calls.put(self.key, row))
        reopened = ContractArchive(self.root).confirmed_calls.calls
        self.assertFalse(reopened.put(self.key, {**row, "pick": "NO"}))
        self.assertEqual(reopened.entries[self.key]["pick"], "YES")
        stats, size = self.root.status()
        self.assertGreaterEqual(next(row["records"] for row in stats if row["journal"] == calls.name), 1)
        self.assertGreater(size, 0)
        expired = dict(row, close=now - timedelta(minutes=1))
        self.assertFalse(reopened.put(self.key + "-expired", expired))
        with self.assertRaises(RuntimeError):
            with reopened.open() as db:
                self.assertTrue(reopened.append(db, self.key + "-rollback", row))
                raise RuntimeError("rollback")
        with reopened.open():
            self.assertNotIn(self.key + "-rollback", reopened.entries)
        import psycopg
        with self.assertRaises(psycopg.Error), self.log.connect() as db:
            db.execute("DELETE FROM oracle_contract_journal WHERE entry_id=%s", (self.key,))

    def test_import_is_idempotent_and_preserves_source(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "quant-shadow-coverage.jsonl"
            Journal(path).put(self.key, {"ticker": self.key, "value": 10})
            local = SqlArchive(self.dsn, tmp)
            self.assertEqual(import_local(local)["quant-shadow-coverage.jsonl"], 1)
            self.assertEqual(import_local(local)["quant-shadow-coverage.jsonl"], 0)
            self.assertTrue(path.exists())
            journal = local.journal("quant-shadow-coverage.jsonl")
            with journal.open():
                self.assertEqual(journal.entries[self.key]["value"], 10)
            Journal(path).put(self.key, {"ticker": self.key, "value": 99}, replace=True)
            with self.assertRaises(ValueError):
                import_local(local)

    def test_settlement_verified_and_scored_after_reopen(self):
        from oracle_contract_data import official_terms
        from test_oracle_contract import market
        now = datetime.now(timezone.utc)
        raw = market(now - timedelta(hours=1))
        raw["ticker"] = self.key
        terms = official_terms("BTC", raw)
        self.assertIsNotNone(terms)
        archive = ContractArchive(self.root)
        archive.confirmed_calls.contracts.put(self.key, terms.as_record())
        with archive.confirmed_calls.calls.open() as db:
            archive.confirmed_calls.calls.append(db, self.key, {
                **terms.as_record(), "pick": "YES", "entry_ask": .6, "fee_estimate": .02,
                "recorded_at": terms.opened + timedelta(minutes=2)}, importing=True)
        final = {**raw, "target": str(terms.target), "result": "yes",
                 "settlement_index": "50001", "settled_at": now.isoformat(),
                 "source": "Kalshi finalized market REST"}
        archive.resolve(now, lambda ticker: final if ticker == self.key else None)
        reopened = ContractArchive(self.root)
        rows = reopened.confirmed_calls.history(reopened.settled(), now)
        result = next(row for row in rows if row["ticker"] == self.key)
        self.assertIs(result["correct"], True)
        self.assertAlmostEqual(result["paper_pnl"], .38)
        snapshot = self.root.live_view(self.key, "atlas-cf-live-math-v1")
        row = next(item for item in snapshot["contracts"] if item["contract"]["ticker"] == self.key)
        self.assertEqual(row["call"]["pick"], "YES")
        self.assertEqual(row["settlement"]["result"], "yes")
        self.assertEqual(snapshot["settlement"]["result"], "yes")
        self.assertIsNone(snapshot["opening"])

    def test_compact_sample_replays_and_forecast_only_contract_remains_settleable(self):
        from oracle_contract_data import official_terms
        from test_oracle_contract import market
        now = datetime.now(timezone.utc)
        raw = market(now - timedelta(hours=1))
        raw["ticker"] = self.key
        terms = official_terms("BTC", raw)
        key = self.key + ":compact-v1"
        self.root.record_sample(key, {"ticker": key, "close": now + timedelta(hours=1)})
        self.root.record_sample(key, {"ticker": key, "close": now + timedelta(hours=2)})
        journal = self.root.journal("kalshi-inputs.jsonl")
        journal.values()
        self.assertEqual(journal.entries[key]["close"], (now + timedelta(hours=1)).isoformat())
        forecasts = self.root.journal("kalshi-forecasts.jsonl")
        with forecasts.open() as db:
            forecasts.append(db, self.key + ":5m", terms.as_record(), importing=True)
        self.assertIn(self.key, [row["ticker"] for row in self.root.pending_settlements(now)])

    def test_shadow_archive_bounded_view_and_deadline(self):
        now = datetime.now(timezone.utc)
        decision = {"ticker": self.key, "minute": int(now.timestamp()//60), "counts": {"Eligible": 2}}
        self.root.record_decision(self.key, decision)
        self.root.record_decision(self.key, {**decision, "counts": {"Different": 10}})
        entries = self.root.journal("btc-scalp-entries.jsonl")
        exits = self.root.journal("btc-scalp-exits.jsonl")
        entry = {"ticker": self.key, "close": now + timedelta(minutes=3), "pick": "YES"}
        self.assertTrue(entries.put(self.key, entry))
        self.assertFalse(entries.put(self.key+"late", {**entry, "close": now+timedelta(seconds=30)}))
        self.assertTrue(exits.put(self.key, {**entry, "reason": "take profit"}))
        self.assertFalse(exits.put(self.key+"expired", {**entry, "close": now-timedelta(seconds=1)}))
        decisions, trades = self.root.experiment_view()
        self.assertEqual(next(r["counts"] for r in decisions if r["ticker"]==self.key), {"Eligible": 2})
        self.assertEqual(next(r["exit"]["reason"] for r in trades if r["entry"]["ticker"]==self.key), "take profit")
