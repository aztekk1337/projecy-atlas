"""Issue and verify Oracle forecasts from the shared Coinbase snapshot."""

import os
import socket
import time

import pandas as pd
import psycopg

from oracle_backtest import analyze
from oracle_feed import ASSETS, MINUTE, CandleFeed
from oracle_storage import open_ledger, settings

AUTHORIZATION = "ATLAS_COINBASE_AUTHORIZED"


def utc_now():
    return pd.Timestamp.now(tz="UTC")


def resolve_due(log, asset, candles, now):
    outcomes = []
    for row in log.due(asset, now):
        target = pd.Timestamp(row["target_at"])
        opened = target - MINUTE
        if opened in candles.index:
            actual, reason = float(candles.at[opened, "Close"]), None
        elif target + 5 * MINUTE <= now:
            actual, reason = None, "Exact target candle unavailable from Coinbase"
        else:
            continue
        outcomes.append((asset, row["issued_at"], row["target_at"], now, actual, reason))
    log.settle(outcomes)


def collect(log, asset, snapshot, analysis, now=None):
    now = utc_now() if now is None else now
    if snapshot.error or not snapshot.fresh(now):
        log.failure(asset, now.floor("min"), "Feed", snapshot.error or "Stale candle snapshot")
        return None, "Forecast paused until the feed returns fresh candles."
    resolve_due(log, asset, snapshot.candles, now)
    model, _, reason = analysis
    if model is None:
        log.failure(asset, now.floor("min"), "Model", reason)
        return None, reason
    saved = log.save(asset, model)
    if saved is None:
        log.failure(asset, now.floor("min"), "Issuance", "Forecast window expired before recording")
        return None, "Forecast window closed before recording."
    # Replay the original issuance if another session or worker recorded it first.
    return {
        "at": saved["issued_at"].isoformat(),
        "target": saved["target_at"].isoformat(),
        "p_up": saved["probability_up"],
        "reference": saved["reference_usd"],
        "predicted_usd": saved["predicted_usd"],
        "version": saved["model_version"],
    }, ""


def run_forever(log, feed):
    cache = {}
    processed = {}
    worker_id = os.environ.get("ATLAS_ORACLE_WORKER_ID") or socket.gethostname()
    started_at = utc_now().to_pydatetime()
    last_heartbeat = float("-inf")
    while True:
        started = time.monotonic()
        healthy = 0
        for asset in ASSETS:
            try:
                snapshot = feed.snapshot(asset)
                revision = snapshot.observed, snapshot.retry_at, snapshot.error
                now = utc_now()
                fresh = snapshot.fresh(now) and not snapshot.error
                if processed.get(asset) == revision:
                    healthy += int(fresh)
                    continue
                if fresh:
                    anchor = snapshot.candles.index[-1]
                    if asset not in cache or cache[asset][0] != anchor:
                        cache[asset] = anchor, analyze(snapshot.candles, anchor + MINUTE)
                    analysis = cache[asset][1]
                else:
                    analysis = None, None, ""
                collect(log, asset, snapshot, analysis)
                processed[asset] = revision
                healthy += int(fresh)
            except (psycopg.Error, OSError, ValueError) as exc:
                print(f"Oracle collector {asset}: {type(exc).__name__}", flush=True)
        if time.monotonic() - last_heartbeat >= 10:
            try:
                log.heartbeat(worker_id, started_at, healthy)
            except (psycopg.Error, OSError, ValueError) as exc:
                print(f"Oracle heartbeat: {type(exc).__name__}", flush=True)
            last_heartbeat = time.monotonic()
        time.sleep(max(0.25, 1 - (time.monotonic() - started)))


def main():
    if os.environ.get(AUTHORIZATION, "").strip().lower() != "true":
        raise SystemExit(f"{AUTHORIZATION} must be enabled to run the collector.")
    config = settings()
    if not config:
        raise SystemExit("Configure ATLAS_ORACLE_DATA_DIR or ATLAS_ORACLE_DATABASE_URL.")
    try:
        log = open_ledger(config)
    except (psycopg.Error, OSError, ValueError):
        raise SystemExit("Oracle could not initialize its prediction ledger.") from None
    feed = CandleFeed()
    webhook = os.environ.get("ATLAS_DISCORD_WEBHOOK_URL", "").strip()
    from oracle_contract_service import archive_path, start_contract_worker
    root = archive_path()
    kalshi = None
    if webhook or (root and os.environ.get("ATLAS_CFBENCHMARKS_AUTHORIZED", "").lower() == "true"):
        from atlas_discord import kalshi_service
        try:
            kalshi = kalshi_service()
        except (ValueError, TypeError):
            print("Kalshi connection unavailable: signing credentials could not be loaded.", flush=True)
    worker = None
    try:
        worker = start_contract_worker(kalshi, root)
    except (OSError, ValueError):
        print("Kalshi contract worker unavailable. Check CF entitlement and archive settings.", flush=True)
    if webhook:
        from atlas_discord import Publisher
        directory = os.environ.get("ATLAS_DISCORD_STATE_DIR") or os.environ.get("ATLAS_ORACLE_DATA_DIR")
        if not directory:
            print("Discord notifications paused: a persistent state directory is required.", flush=True)
        else:
            try:
                Publisher(directory, log, feed, webhook, kalshi,
                          contracts=worker.archive if worker else None).start()
            except (OSError, ValueError):
                print("Discord notifications paused: check the webhook URL and state directory.", flush=True)
    run_forever(log, feed)


if __name__ == "__main__":
    main()
