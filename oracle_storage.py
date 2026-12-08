"""Select one authoritative Oracle ledger for the app and standalone worker."""

import os

from oracle_jsonl import JsonlForecastLog
from oracle_log import ForecastLog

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
