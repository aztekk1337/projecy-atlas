"""Issue and verify Oracle forecasts from the shared Coinbase snapshot."""

import os
import socket
import time

import pandas as pd
import psycopg

from oracle_backtest import analyze
from oracle_feed import ASSETS, MINUTE, CandleFeed
from oracle_storage import open_ledger, settings, storage_problem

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
        for asset in ASSETS if feed is not None else ():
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
                reason = storage_problem(exc)
                print(f"Oracle collector {asset}: {reason}", flush=True)
                try:
                    log.failure(asset, utc_now().floor("min"), "Recording", reason)
                except (psycopg.Error, OSError, ValueError):
                    pass  # The sanitized failure is already present in process logs.
        if feed is not None and time.monotonic() - last_heartbeat >= 60:
            try:
                log.heartbeat(worker_id, started_at, healthy)
            except (psycopg.Error, OSError, ValueError) as exc:
                print(f"Oracle heartbeat: {type(exc).__name__}", flush=True)
            last_heartbeat = time.monotonic()
        time.sleep(max(0.25, 1 - (time.monotonic() - started)))


def start_services(log, feed, get=os.environ.get, market=None):
    from atlas_discord import Publisher, kalshi_service
    from oracle_contract_service import ContractArchive, archive_path, local_archive_path, start_contract_worker

    webhook = get("ATLAS_DISCORD_WEBHOOK_URL")
    root = archive_path(get)
    local_root = local_archive_path(get)
    kalshi = market
    if kalshi is None and (webhook or root):
        try:
            kalshi = kalshi_service(get)
        except (ValueError, TypeError):
            print("Kalshi signing credentials could not be loaded.", flush=True)
    try:
        start_contract_worker(kalshi, root, get, feed, ledger=log)
        if kalshi and local_root and str(get('ATLAS_RELIABILITY_SOAK', '')).strip().lower() == 'true':
            from atlas_reliability_soak import start_soak
            start_soak(kalshi, local_root)
    except (OSError, ValueError, TypeError):
        print("Kalshi contract worker unavailable. Check CF entitlement, signing key and storage.", flush=True)
    try:
        from oracle_finance_monitor import start_finance_monitor

        start_finance_monitor(local_root, get)
    except (OSError, ValueError, TypeError):
        print("Finance monitor unavailable. Check the configured series and private directory.", flush=True)
    if webhook:
        directory = get("ATLAS_DISCORD_STATE_DIR") or get("ATLAS_ORACLE_DATA_DIR")
        if not directory:
            print("Discord requires a persistent state directory.", flush=True)
        else:
            try:
                from oracle_quant_capture import QuantArchive

                research = (QuantArchive(root) if root and
                            str(get("ATLAS_QUANT_DISCORD_AUTHORIZED", "")).strip().lower() == "true" else None)
                reversal = None
                if research and local_root and str(get("ATLAS_REVERSAL_DISCORD_AUTHORIZED", "")).strip().lower() == "true":
                    from oracle_jsonl import Journal
                    from pathlib import Path

                    reversal = Journal(Path(local_root) / "reversal-events.jsonl", timestamp_field="as_of")
                Publisher(directory, log, feed, webhook, kalshi, reversal=reversal,
                          contracts=ContractArchive(root) if root else None, research=research,
                          leviathan=str(get("ATLAS_LEVIATHAN_DISCORD_AUTHORIZED", "")).strip().lower() == "true",
                          confirmed=str(get("ATLAS_CONFIRMED_DISCORD_AUTHORIZED", "")).strip().lower() == "true",
                          legacy=str(get("ATLAS_LEGACY_DISCORD_ALERTS", "")).lower() == "true").start()
            except (OSError, ValueError):
                print("Discord publisher could not start. Check the webhook URL and state directory.", flush=True)


def main():
    config = settings()
    if not config:
        raise SystemExit("Configure ATLAS_ORACLE_DATA_DIR or ATLAS_ORACLE_DATABASE_URL.")
    try:
        log = open_ledger(config)
    except (psycopg.Error, OSError, ValueError) as exc:
        raise SystemExit(storage_problem(exc)) from None
    feed = CandleFeed() if os.environ.get(AUTHORIZATION, "").strip().lower() == "true" else None
    start_services(log, feed)
    run_forever(log, feed)


if __name__ == "__main__":
    main()
