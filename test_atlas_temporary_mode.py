from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from atlas_fomo_worker import Checkpoint
from oracle_contract_service import ContractArchive, archive_path
from market_dashboard import setting
from oracle_storage import open_ledger, settings
from test_atlas_fomo_worker import scan


class TemporaryModeTests(TestCase):
    def test_oracle_ui_and_collector_share_files_and_ignore_preserved_prisma(self):
        with TemporaryDirectory() as tmp, patch("oracle_storage._temporary_oracle_directory", return_value=tmp), \
                patch("psycopg.connect", side_effect=AssertionError("SQL must not be accessed")):
            config = {"ATLAS_TEMPORARY_FILE_MODE": "true", "ATLAS_ORACLE_DATABASE_URL": "preserved"}
            self.assertEqual(settings(config.get), ("jsonl", tmp))
            self.assertEqual(archive_path(config.get), tmp)
            self.assertEqual(open_ledger(settings(config.get)).health(), ([], []))
            archive = ContractArchive(archive_path(config.get))
            self.assertEqual(archive.settled(), {})
            self.assertTrue(archive.decision_log.journal.put("fixture", {"reason": "synthetic"}))
            other = ContractArchive(archive_path(config.get))
            self.assertEqual(other.decision_log.journal.values(), [{"reason": "synthetic"}])
            self.assertEqual(settings({"ATLAS_ORACLE_DATABASE_URL": "preserved"}.get),
                             ("postgres", "preserved"))

    def test_legacy_fomo_account_is_copied_not_reset_on_explicit_cutover(self):
        with TemporaryDirectory() as tmp:
            config = {"ATLAS_FOMO_DATA_DIR": tmp, "ATLAS_FOMO_STORAGE": "sqlite"}
            old = Checkpoint(config.get)
            original = scan(old)
            original_bytes = old.path.read_bytes()
            config["ATLAS_TEMPORARY_FILE_MODE"] = "true"
            file = Checkpoint(config.get)
            self.assertEqual(file.mode, "json")
            with self.assertRaises(ValueError):
                file.load(read_only=True)
            self.assertFalse(Path(tmp, "fomo.json").exists())
            self.assertEqual(file.load(), (1, original))
            self.assertEqual(old.path.read_bytes(), original_bytes)
            with patch("atlas_fomo_worker.sqlite3.connect", side_effect=AssertionError("legacy must not reopen")):
                self.assertEqual(Checkpoint(config.get).load(), (1, original))

    def test_hosted_default_respects_external_worker_and_explicit_override(self):
        with patch("market_dashboard.os.environ", {}), \
                patch("market_dashboard.st.session_state", {"_atlas_hosted_file_default": True}):
            with patch("market_dashboard.st.secrets", {}):
                self.assertEqual(setting("ATLAS_TEMPORARY_FILE_MODE"), "true")
            for secrets in ({"ATLAS_ORACLE_EXTERNAL_COLLECTOR": True},
                            {"ATLAS_FOMO_MODE": "external"},
                            {"ATLAS_FOMO_DATABASE_URL": "do-not-use"},
                            {"ATLAS_ORACLE_HISTORY_URL": "https://example.invalid/history"}):
                with patch("market_dashboard.st.secrets", secrets):
                    self.assertIsNone(setting("ATLAS_TEMPORARY_FILE_MODE"))
            with patch("market_dashboard.st.secrets", {"ATLAS_TEMPORARY_FILE_MODE": False}):
                self.assertEqual(setting("ATLAS_TEMPORARY_FILE_MODE"), "false")

    def test_in_process_cutover_waits_for_old_writer_before_starting_files(self):
        from atlas_fomo_ui import embedded_worker
        old = Mock()
        old.store.mode = "sqlite"
        old.store.dsn = None
        with patch("atlas_fomo_ui._worker", return_value=old), \
                patch("atlas_fomo_ui._file_worker") as files, \
                patch("atlas_fomo_ui.temporary_file_mode", return_value=True):
            old.thread.is_alive.return_value = True
            self.assertEqual(embedded_worker(), (old, True))
            old.stop.set.assert_called_once()
            files.assert_not_called()
            old.thread.is_alive.return_value = False
            self.assertEqual(embedded_worker(), (files.return_value, False))
            files.assert_called_once()

    def test_remote_fomo_account_is_not_replaced_with_a_fresh_balance(self):
        config = {"ATLAS_TEMPORARY_FILE_MODE": "true", "ATLAS_FOMO_DATABASE_URL": "preserved"}
        with self.assertRaisesRegex(ValueError, "explicit migration"):
            Checkpoint(config.get)
