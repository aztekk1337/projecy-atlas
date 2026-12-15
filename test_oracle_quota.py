from contextlib import contextmanager
from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch

import psycopg

from oracle_contract_model import CHECKPOINTS
from oracle_contract_service import ContractArchive
from oracle_quota import oracle_connect
from oracle_sql_archive import SqlArchive
from oracle_storage import storage_problem


class QuotaTests(TestCase):
    def test_quota_blocks_shared_retries_but_retries_after_cooldown(self):
        with patch("oracle_quota._BLOCKED", {}), patch("oracle_quota.time.monotonic") as clock, \
             patch("oracle_quota.psycopg.connect") as connect:
            clock.return_value = 100
            connect.side_effect = [psycopg.OperationalError("private context: planLimitReached"), Mock()]
            with self.assertRaisesRegex(psycopg.Error, "^Prisma operation limit reached"):
                with oracle_connect("dsn"):
                    pass
            with self.assertRaises(psycopg.Error) as blocked:
                with oracle_connect("dsn"):
                    pass
            self.assertNotIn("private context", str(blocked.exception))
            self.assertIn("Saved history remains intact", storage_problem(blocked.exception))
            self.assertEqual(connect.call_count, 1)
            clock.return_value = 401
            connect.side_effect = None
            connect.return_value = MagicMock()
            with oracle_connect("dsn"):
                pass
            self.assertEqual(connect.call_count, 2)

    def test_compact_sql_training_never_writes_twice_per_observed_contract(self):
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        terms = Mock(ticker="TEST", asset="BTC", closes=now)
        terms.as_record.return_value = {"ticker": terms.ticker}
        wanted = CHECKPOINTS[int(now.timestamp() // 900) % len(CHECKPOINTS)] * 60
        root = SqlArchive("unused")
        with patch.object(SqlArchive, "record_sample") as put:
            archive = ContractArchive(root)
            archive.inputs(terms, now, (wanted - 20,))
            put.assert_not_called()
            archive.inputs(terms, now, (wanted,))
            archive.inputs(terms, now, (wanted - 1,))
            put.assert_called_once()

    def test_live_and_settlement_views_use_one_autocommit_query_each(self):
        db = Mock()
        @contextmanager
        def connect(*args, **kwargs):
            self.assertTrue(kwargs["autocommit"])
            yield db
        root = SqlArchive("unused")
        with patch("oracle_sql_archive.oracle_connect", side_effect=connect):
            db.execute.return_value.fetchall.return_value = [
                {"contract": None, "opening": {"x": 1}, "current_settlement": {"result": "yes"}}]
            self.assertEqual(root.live_view("A", "v"), {
                "contracts": [], "opening": {"x": 1}, "settlement": {"result": "yes"}})
            db.execute.assert_called_once()
            db.reset_mock()
            db.execute.return_value.fetchall.return_value = [{"data": {"ticker": "A"}}]
            self.assertEqual(root.pending_settlements(datetime.now(timezone.utc)), [{"ticker": "A"}])
            db.execute.assert_called_once()
