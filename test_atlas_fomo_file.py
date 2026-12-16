from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import atlas_fomo_worker as worker
from test_atlas_fomo_worker import scan
from test_atlas_fomo import MINUTE, NOW


class FileCheckpointTests(TestCase):
    def setUp(self):
        parent = TemporaryDirectory()
        self.addCleanup(parent.cleanup)
        self.root = Path(parent.name)
        self.env = {"ATLAS_FOMO_DATA_DIR": parent.name}

    def test_json_restart_and_cas_without_any_sql(self):
        with patch("atlas_fomo_worker.sqlite3.connect", side_effect=AssertionError("SQLite is disabled")), \
             patch("psycopg.connect", side_effect=AssertionError("PostgreSQL is disabled")):
            first = worker.Checkpoint(self.env.get)
            self.assertEqual(first.mode, "json")
            state = scan(first)
            reopened = worker.Checkpoint(self.env.get)
            self.assertEqual(reopened.load(read_only=True), (1, state))
            with ThreadPoolExecutor(max_workers=3) as pool:
                attempts = list(pool.map(lambda _: worker.Checkpoint(self.env.get).save(1, state), range(3)))
            self.assertEqual(sum(attempts), 1)
            self.assertEqual(reopened.load()[0], 2)
            self.assertEqual(os.stat(first.path).st_mode & 0o777, 0o600)
            self.assertEqual(scan(reopened, NOW + MINUTE, price=.02)["history"][-1]["side"], "SELL")
            self.assertFalse((self.root / "fomo.sqlite3").exists())

    def test_existing_sqlite_preserved_until_explicit_migration(self):
        old = worker.Checkpoint(dict(self.env, ATLAS_FOMO_STORAGE="sqlite").get)
        state = scan(old)
        self.assertEqual(worker.Checkpoint(self.env.get).mode, "sqlite")
        snapshot = old.path.read_bytes()
        strict = dict(self.env, ATLAS_FOMO_STORAGE="json")
        with self.assertRaisesRegex(ValueError, "Migrate"):
            worker.Checkpoint(strict.get)
        self.assertEqual(worker.migrate_sqlite(self.root), 1)
        self.assertEqual(old.path.read_bytes(), snapshot)
        self.assertEqual(worker.Checkpoint(strict.get).load(), (1, state))
        with self.assertRaisesRegex(ValueError, "already exists"):
            worker.migrate_sqlite(self.root)

    def test_failed_replace_does_not_lose_last_good_state(self):
        store = worker.Checkpoint(self.env.get)
        old = scan(store)
        with patch("atlas_fomo_file.os.replace", side_effect=OSError("fixture")):
            with self.assertRaises(OSError):
                scan(store, NOW + MINUTE, price=.02)
        self.assertEqual(store.load(), (1, old))
        self.assertEqual(list(self.root.glob(".fomo-*")), [])

    def test_corrupt_checkpoint_neither_resets_nor_starts_provider(self):
        store = worker.Checkpoint(self.env.get)
        scan(store)
        store.path.write_text("corrupt", encoding="utf-8")
        with self.assertRaises(ValueError):
            worker.tick(store, None, clock=lambda: NOW + MINUTE)
        self.assertEqual(store.path.read_text(), "corrupt")
