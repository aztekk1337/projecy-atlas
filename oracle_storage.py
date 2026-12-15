"""Select one authoritative Oracle ledger for the app and standalone worker."""

import os

from oracle_jsonl import JsonlForecastLog
from oracle_log import ForecastLog
from oracle_quota import quota_exceeded

DATA_DIR = "ATLAS_ORACLE_DATA_DIR"
DATABASE = "ATLAS_ORACLE_DATABASE_URL"


def settings(get=os.environ.get):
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
