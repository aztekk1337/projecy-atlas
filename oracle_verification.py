"""Read-only checks of Oracle's persisted evidence; never place or settle trades."""
from datetime import timedelta

HEARTBEAT_MAX = timedelta(seconds=90)
FORECAST_MAX = timedelta(minutes=5)
SETTLEMENT_GRACE = timedelta(minutes=30)


def ledger_checks(workers, activity, now, worker_id=None):
    """A reachable database is not evidence that predictions are being collected."""
    eligible = [w for w in workers if worker_id is None or w["worker_id"] == worker_id]
    active = [w for w in eligible if timedelta(0) <= now - w["heartbeat_at"] < HEARTBEAT_MAX]
    checks = [{"Check": "Ledger read", "Status": "PASS", "Evidence": "Storage query succeeded"},
              {"Check": "Committed collector heartbeat", "Status": "PASS" if active else "WAITING",
               "Evidence": f"{len(active)} recent worker(s)" if active else "No heartbeat within 90 seconds"}]
    recent = [row for row in activity if row["last_prediction"] is not None and
              timedelta(0) <= now - row["last_prediction"] <= FORECAST_MAX]
    resolved = [row for row in activity if row["last_resolution"] is not None]
    checks += [{"Check": "Recent direction forecasts", "Status": "PASS" if recent else "WAITING",
                "Evidence": f"{len(recent)} asset(s) recorded in the last five minutes"},
               {"Check": "Direction result records", "Status": "PASS" if resolved else "WAITING",
                "Evidence": f"{len(resolved)} asset(s) with saved result records (including unscorable records)"}]
    return checks


def contract_checks(history, now):
    from datetime import datetime
    calls = [row for row in history if row.get("pick") in ("YES", "NO")]
    verified = [row for row in calls if row.get("kalshi_result") in ("YES", "NO")]
    pending = [row for row in calls if row not in verified and
               datetime.fromisoformat(str(row["close"])) <= now]
    overdue = [row for row in pending if now - datetime.fromisoformat(str(row["close"])) > SETTLEMENT_GRACE]
    return [
        {"Check": "Saved confirmed calls", "Status": "PASS" if calls else "WAITING",
         "Evidence": f"{len(calls)} call(s) in recent archive"},
        {"Check": "Official Kalshi call results", "Status": "REVIEW" if overdue else "PASS" if verified else "WAITING",
         "Evidence": f"{len(verified)} verified · {len(pending)} awaiting final result · {len(overdue)} pending over 30 min"},
    ]


def kalshi_heartbeat_check(workers, now, worker_id=None):
    active = [w for w in workers if w["worker_id"].startswith("kalshi:")
              and (worker_id is None or w["worker_id"] == "kalshi:" + worker_id)
              and timedelta(0) <= now - w["heartbeat_at"] < HEARTBEAT_MAX]
    fresh = max((row["successful_assets"] for row in active), default=0)
    return {"Check": "Kalshi collector heartbeat", "Status": "PASS" if active and fresh else "WAITING",
            "Evidence": f"{len(active)} active worker(s) · {fresh} asset(s) with recent complete inputs"}
