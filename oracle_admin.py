"""Prepare or check the managed Oracle ledger without printing connection strings."""
import argparse
from datetime import datetime, timezone
import os

import psycopg

from oracle_log import ForecastLog


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("init", "check-collector"))
    args = parser.parse_args()
    dsn = os.environ.get("ATLAS_ORACLE_DATABASE_URL")
    if not dsn:
        parser.exit(1, "Configure ATLAS_ORACLE_DATABASE_URL in the environment.\n")
    try:
        log = ForecastLog(dsn, initialize=args.action == "init")
        if args.action == "check-collector":
            workers, _ = log.health()
            worker_id = os.environ.get("ATLAS_ORACLE_WORKER_ID")
            now = datetime.now(timezone.utc)
            if not any((worker_id is None or row["worker_id"] == worker_id)
                       and (now - row["heartbeat_at"]).total_seconds() < 90 for row in workers):
                parser.exit(1, "No recent collector heartbeat.\n")
    except psycopg.Error as exc:
        parser.exit(1, f"Oracle database operation failed ({type(exc).__name__}).\n")
    print("Oracle database check passed.")


if __name__ == "__main__":
    main()
