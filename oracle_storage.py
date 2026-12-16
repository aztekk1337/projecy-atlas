"""Select one authoritative Oracle ledger for the app and standalone worker."""

import os
import tempfile
from threading import Lock

from oracle_jsonl import JsonlForecastLog
from oracle_log import ForecastLog
from oracle_quota import quota_exceeded

DATA_DIR = "ATLAS_ORACLE_DATA_DIR"
DATABASE = "ATLAS_ORACLE_DATABASE_URL"


def temporary_file_mode(get=os.environ.get):
    return str(get("ATLAS_TEMPORARY_FILE_MODE", "")).strip().lower() == "true"


_temporary_directory = None
_temporary_lock = Lock()


def _temporary_oracle_directory():
    # The dashboard and its embedded worker share a process, not a durable disk.
    global _temporary_directory
    with _temporary_lock:
        if _temporary_directory is None:
            _temporary_directory = tempfile.mkdtemp(prefix="atlas-oracle-scratch-")
        return _temporary_directory


def temporary_oracle_directory(get=os.environ.get):
    return _temporary_oracle_directory() if temporary_file_mode(get) else None


def settings(get=os.environ.get):
    if directory := temporary_oracle_directory(get):
        return "jsonl", directory
    # Preserve existing explicitly configured PostgreSQL deployments.
    directory = (get(DATA_DIR) or get("ATLAS_DISCORD_STATE_DIR") or "").strip()
    dsn = (get(DATABASE) or "").strip()
    if dsn:
        return "postgres", dsn
    if directory:
        return "jsonl", directory
    return None


def open_ledger(config, initialize=None):
    backend, location = config
    if backend == "jsonl":
        return JsonlForecastLog(location)
    return ForecastLog(location, initialize=initialize)


def storage_problem(error):
    """Explain operator actions without exposing paths, credentials or database DSNs."""
    import errno

    if quota_exceeded(error):
        return "Prisma operation limit reached. Saved history remains intact; new records are paused until access is restored."

    if isinstance(error, OSError):
        messages = {errno.EACCES: "Storage permission denied. Grant the service user write access.",
                    errno.EROFS: "Storage is read-only. Mount a writable persistent directory.",
                    errno.ENOSPC: "Storage is full. Free space on the prediction volume.",
                    errno.ENOTDIR: "The configured prediction path is not a directory.",
                    errno.EISDIR: "A prediction journal path points to a directory."}
        return messages.get(error.errno, "Prediction storage I/O failed. Check the persistent volume.")
    if isinstance(error, ValueError):
        return "Prediction journal or forecast data is invalid. Check the collector logs and ledger backup."
    return "PostgreSQL is unreachable. Check the configured connection or use a persistent JSONL directory."
