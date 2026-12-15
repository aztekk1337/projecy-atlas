"""Phone disconnects, restarts, overlapping workers and storage outages."""
from datetime import timedelta
import os
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest

import atlas_fomo_worker as worker
from test_atlas_fomo import MINUTE, NOW, pool, quote


def scan(store, at=NOW, *, armed=True, price=.01, offline=False):
    feed = Mock()
    feed.scan.return_value = ([], ["Offline"]) if offline else ([pool(observed=at.isoformat())], [])
    return worker.tick(store, feed, armed=armed, clock=lambda: at,
                       quotes=lambda items: {p["id"]: quote(at, price=price) for p in items})


class WorkerTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = {"ATLAS_FOMO_DATA_DIR": tmp.name}
        self.store = worker.Checkpoint(self.config.get)

    def test_oracle_quota_exhaustion_cannot_stop_fomo_or_spend_oracle_operations(self):
        config = {"ATLAS_ORACLE_DATABASE_URL": "postgresql://unused.invalid/db",
                  "ATLAS_ORACLE_MANAGED_SCHEMA": "true"}
        with patch("atlas_fomo_worker.Path.home", return_value=self.store.path.parent), \
             patch("psycopg.connect", side_effect=AssertionError("unexpected Oracle query")) as connect:
            first = worker.Checkpoint(config.get)
            self.assertIn("Temporary", first.label)
            self.assertEqual(scan(first)["cash"], 45)
            restored = worker.Checkpoint(config.get)
            second = scan(restored, NOW + MINUTE, price=.02)
            self.assertEqual(second["scans"], 2)
            self.assertEqual(second["history"][-1]["side"], "SELL")
            connect.assert_not_called()

    def test_configured_fomo_db_failure_does_not_switch_balances(self):
        config = dict(self.config, ATLAS_FOMO_DATABASE_URL="postgresql://dedicated.invalid/db")
        store = worker.Checkpoint(config.get)
        with patch("psycopg.connect", side_effect=OSError("offline")):
            with self.assertRaises(OSError):
                scan(store)
        self.assertFalse(store.path.exists())

    def test_no_browser_restart_quote_outage_exit_and_duplicate_mint(self):
        first = scan(self.store)
        self.assertEqual(first["cash"], 45)
        restarted = worker.Checkpoint(self.config.get)
        # A reconnect during cooldown must not call a data provider.
        same = worker.tick(restarted, None, clock=lambda: NOW + timedelta(seconds=59))
        self.assertEqual(same, first)
        second = scan(restarted, NOW + MINUTE, armed=False, price=.02, offline=True)
        self.assertFalse(second["positions"])
        self.assertEqual(second["history"][-1]["reason"], "Gain target")
        third = scan(self.store, NOW + 2 * MINUTE)
        self.assertEqual(third["scans"], 3)
        self.assertEqual(third["rows"][0]["reason"], "Already tested")
        self.assertEqual(third["cash"], second["cash"])
        self.assertEqual(len(third["history"]), 2)

    def test_concurrent_loser_discards_its_fill(self):
        feed = Mock()
        def concurrent_scan():
            scan(self.store, armed=False)
            return [pool()], []
        feed.scan.side_effect = concurrent_scan
        result = worker.tick(self.store, feed, clock=lambda: NOW,
                             quotes=lambda items: {p["id"]: quote() for p in items})
        self.assertEqual(result["cash"], 50)
        self.assertEqual(result["scans"], 1)
        self.assertFalse(result["armed"])
        self.assertFalse(self.store.save(0, result))
        self.assertTrue(self.store.save(1, result))
        self.assertFalse(self.store.save(1, result))

    def test_load_failure_does_not_reset_or_disclose_secrets(self):
        prior = scan(self.store)
        background = worker.Worker(self.store, None, True)
        background.state = prior
        with patch.object(self.store, "load", side_effect=OSError("private URL")), \
             patch.object(background.stop, "wait", side_effect=lambda _: background.stop.set()), \
             patch("builtins.print") as log:
            background.run()
        self.assertNotIn("private URL", str(log.call_args_list))
        self.assertEqual(background.snapshot(), (prior, True))
        self.assertEqual(self.store.load(), (1, prior))

    def test_failed_save_never_publishes_unsaved_fills(self):
        scan(self.store, armed=False)
        with patch.object(self.store, "save", side_effect=OSError):
            with self.assertRaises(OSError):
                scan(self.store, NOW + MINUTE)
        self.assertFalse(self.store.load()[1]["positions"])
        self.assertEqual(scan(self.store, NOW + MINUTE)["cash"], 45)

    def test_stop_and_restart_without_fake_trades_across_gaps(self):
        first = scan(self.store)
        later = NOW + timedelta(hours=9)
        feed = Mock()
        feed.scan.return_value = ([], ["Outage"])
        state = worker.tick(self.store, feed, clock=lambda: later, quotes=lambda _: {})
        self.assertEqual(state["scans"], 2)
        self.assertEqual(state["cash"], first["cash"])
        self.assertFalse(next(iter(state["positions"].values()))["marked"])
        self.assertEqual(scan(self.store, later + MINUTE)["history"][-1]["reason"], "Time limit")

    def test_feed_is_cached_across_tabs_but_revisits_young_pools(self):
        feed = worker.PoolFeed()
        item = pool(age_minutes=18)
        with patch("atlas_fomo.discover", return_value=([item], [])) as discover:
            feed.scan()
            feed.scan()
            self.assertEqual(discover.call_count, 1)
            feed.expires = 0
            feed.scan()
            discover.assert_called_with([item["address"]])

    def test_read_only_monitor_fresh_stale_and_error(self):
        state = scan(self.store)
        with patch("atlas_fomo_ui.worker_snapshot", return_value=(state, False, "Test")) as snapshot, \
             patch("atlas_fomo.utc_now", return_value=NOW) as clock:
            app = AppTest.from_string("from atlas_fomo_ui import fomo_panel; fomo_panel()", default_timeout=15).run()
            self.assertFalse(list(app.exception))
            self.assertFalse(list(app.toggle))
            self.assertTrue(any("Auto paper" in c.value for c in app.caption))
            clock.return_value = NOW + 3 * MINUTE
            app.run()
            self.assertTrue(any("paused" in w.value for w in app.warning))
            snapshot.return_value = (None, True, "Test")
            app.run()
            self.assertTrue(any("failed" in w.value for w in app.warning))
            self.assertFalse(list(app.exception))

    def test_external_reader_does_not_start_embedded_worker(self):
        scan(self.store, armed=False)
        from atlas_fomo_ui import external_snapshot, worker_snapshot
        external_snapshot.clear()
        self.addCleanup(external_snapshot.clear)
        with patch("atlas_fomo_ui.setting", self.config.get), patch("atlas_fomo_ui._worker") as start:
            state, failed, _ = worker_snapshot("external")
            start.assert_not_called()
            self.assertFalse(failed)
            self.assertEqual(state["cash"], 50)
            self.assertEqual(self.store.load()[0], 1)

    @skipUnless(os.getenv("ATLAS_ORACLE_TEST_DATABASE_URL"), "dedicated test PostgreSQL not configured")
    def test_postgres_checkpoint_round_trip_and_cas(self):
        import psycopg
        from uuid import uuid4
        dsn = os.environ["ATLAS_ORACLE_TEST_DATABASE_URL"]
        schema = "fomo_test_" + uuid4().hex
        with psycopg.connect(dsn, autocommit=True) as db:
            db.execute("CREATE SCHEMA " + schema)
            try:
                test_url = psycopg.conninfo.make_conninfo(dsn, options="-c search_path=" + schema)
                store = worker.Checkpoint({"ATLAS_FOMO_DATABASE_URL": test_url}.get)
                first = scan(store)
                self.assertEqual(store.load(), (1, first))
                self.assertFalse(store.save(0, first))
                second = scan(store, NOW + MINUTE, price=.007)
                self.assertFalse(store.save(1, first))
                self.assertEqual(store.load(), (2, second))
                self.assertEqual(second["history"][-1]["reason"], "Loss limit")
            finally:
                db.execute("DROP SCHEMA " + schema + " CASCADE")
