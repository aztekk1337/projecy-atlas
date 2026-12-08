"""Prepare or check the managed Oracle ledger without printing connection strings."""
import argparse
from datetime import datetime, timezone
import os

import psycopg

from oracle_storage import open_ledger, settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("init", "check-collector"))
    args = parser.parse_args()
    config = settings()
    if not config:
        parser.exit(1, "Configure ATLAS_ORACLE_DATA_DIR or ATLAS_ORACLE_DATABASE_URL.\n")
    try:
        log = open_ledger(config, initialize=args.action == "init")
        if args.action == "check-collector":
            workers, _ = log.health()
            worker_id = os.environ.get("ATLAS_ORACLE_WORKER_ID")
            now = datetime.now(timezone.utc)
            if not any((worker_id is None or row["worker_id"] == worker_id)
                       and (now - row["heartbeat_at"]).total_seconds() < 90 for row in workers):
                parser.exit(1, "No recent collector heartbeat.\n")
    except (psycopg.Error, OSError, ValueError) as exc:
        parser.exit(1, f"Oracle storage operation failed ({type(exc).__name__}).\n")
    print("Oracle storage check passed.")


if __name__ == "__main__":
    main()
