"""Prepare or check the managed Oracle ledger without printing connection strings."""
import argparse
from datetime import datetime, timezone
import os
import json
import time

import psycopg

from oracle_storage import open_ledger, settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("init", "check-collector", "check-reference", "test-discord"))
    parser.add_argument("--seconds", type=int, default=15, help="Reference probe duration (1–120 seconds)")
    args = parser.parse_args()
    if args.action == "check-reference":
        if not 1 <= args.seconds <= 120:
            parser.error("--seconds must be between 1 and 120")
        raise SystemExit(check_reference(args.seconds))
    if args.action == "test-discord":
        raise SystemExit(test_discord())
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


def check_reference(seconds):
    from atlas_discord import kalshi_service
    from oracle_contract_data import INDICES
    from oracle_reference import CHANNEL

    if os.getenv("ATLAS_KALSHI_AUTHORIZED", "").strip().lower() != "true":
        print("Kalshi market data authorization is disabled.")
        return 1
    if not os.getenv("ATLAS_KALSHI_KEY_ID") or not os.getenv("ATLAS_KALSHI_PRIVATE_KEY"):
        print("Kalshi signing configuration is missing.")
        return 1
    if os.getenv("ATLAS_CFBENCHMARKS_AUTHORIZED", "").strip().lower() != "true":
        print("CF Benchmarks authorization is disabled in server configuration.")
        return 1
    try:
        service = kalshi_service()
    except (TypeError, ValueError):
        print("Kalshi signing configuration is invalid.")
        return 1
    try:
        time.sleep(seconds)
        now = datetime.now(timezone.utc)
        rows = [row for index in INDICES.values() for row in service.reference_diagnostics(index, now)]
        print(json.dumps(rows, indent=2))
        return int(not rows or any(row["Status"] != "Live" for row in rows if row["Channel"] == CHANNEL))
    finally:
        service.stop.set()
        service.wakeup.set()


def test_discord():
    """Send one operator-requested diagnostic. No synthetic prediction is posted."""
    from atlas_discord import embed
    from discord_delivery import post, webhook_url

    try:
        webhook = webhook_url(os.environ.get("ATLAS_DISCORD_WEBHOOK_URL"))
    except ValueError:
        print("Discord webhook is missing or invalid. Nothing was sent.")
        return 1
    now = datetime.now(timezone.utc)
    status, _, message = post(webhook, embed("Atlas Oracle · Diagnostic only",
                                     "This tests webhook connectivity.", "operator-diagnostic", when=now))
    print(json.dumps({"status": status, "message_id": message}))
    return int(status != "sent" or not message)


if __name__ == "__main__":
    main()
