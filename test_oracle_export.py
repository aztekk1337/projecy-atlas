from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg import sql as pgsql
from psycopg.conninfo import make_conninfo

from oracle_export import NAMES, export_snapshot, verify_snapshot
from oracle_jsonl import JsonlForecastLog
from oracle_sql_archive import SqlArchive, journal
from oracle_log import ForecastLog


class SnapshotSafetyTests(TestCase):
    def test_failed_export_leaves_no_partial_store(self):
        with TemporaryDirectory() as tmp:
            with patch("oracle_export.oracle_connect", side_effect=OSError("simulated failure")):
                with self.assertRaises(OSError):
                    export_snapshot("unused", tmp)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_refuses_public_directory_before_connecting(self):
        with TemporaryDirectory() as tmp:
            os.chmod(tmp, 0o755)
            with patch("oracle_export.oracle_connect") as connect:
                with self.assertRaises(ValueError):
                    export_snapshot("unused", tmp)
                connect.assert_not_called()


@skipUnless(os.getenv("ATLAS_ORACLE_TEST_DATABASE_URL"), "requires isolated test database")
class SnapshotRoundtripTests(TestCase):
    def setUp(self):
        base = os.environ["ATLAS_ORACLE_TEST_DATABASE_URL"]
        schema = "snapshot_" + uuid4().hex
        with psycopg.connect(base, autocommit=True) as db:
            db.execute(pgsql.SQL("CREATE SCHEMA {}").format(pgsql.Identifier(schema)))

        def drop():
            with psycopg.connect(base, autocommit=True) as db:
                db.execute(pgsql.SQL("DROP SCHEMA {} CASCADE").format(pgsql.Identifier(schema)))
        self.addCleanup(drop)
        self.dsn = make_conninfo(base, options=f"-c search_path={schema}")

    def test_records_reopen_and_append_locally_without_postgres(self):
        dsn = self.dsn
        stamp = datetime.now(timezone.utc)
        sql = ForecastLog(dsn)
        key = "TEST-" + uuid4().hex
        issued = stamp.replace(second=0, microsecond=0)
        target = issued + timedelta(minutes=15)
        sql.save("BTC", {"at": issued, "target": target, "version": "snapshot-fixture",
                          "p_up": .61, "predicted_usd": 102, "reference": 100,
                          "base_rate_up": .5})
        sql.settle([("BTC", issued, target, target, 101, None)])
        sql.failure("BTC", issued, key, "fixture")
        sql.heartbeat(key, issued, 1)
        archive = SqlArchive(dsn)
        archive.journal("confirmed-btc-contracts.jsonl").put(key, {"ticker": key})
        with TemporaryDirectory() as tmp:
            snapshot, counts = export_snapshot(dsn, tmp)
            self.assertEqual(set(counts), NAMES)
            self.assertEqual(counts, verify_snapshot(snapshot))
            with patch("oracle_quota.psycopg.connect", side_effect=AssertionError("should be offline")):
                local = JsonlForecastLog(snapshot)
                fresh = next(row for row in local.history("BTC") if row["issued_at"] == issued)
                self.assertEqual(fresh["actual_usd"], 101)
                self.assertIn(key, {row["ticker"] for row in journal(snapshot, "confirmed-btc-contracts.jsonl").values()})
                self.assertTrue(journal(snapshot, "kalshi-settlements.jsonl").put(key, {"ticker": key}))
                self.assertIn(key, {row["ticker"] for row in journal(snapshot, "kalshi-settlements.jsonl").values()})
            with self.assertRaisesRegex(ValueError, "checksum or count"):
                verify_snapshot(snapshot)
            self.assertFalse(any(p.name.startswith(".oracle-export-") for p in Path(tmp).iterdir()))
