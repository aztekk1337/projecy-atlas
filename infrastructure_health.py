"""Operator-facing status with sanitized connection and collector telemetry."""

from datetime import datetime, timezone
import json
from pathlib import Path

import pandas as pd
import psycopg
import streamlit as st

from market_dashboard import contract_quote, exchange_quote, setting, timing
from oracle_prediction_ui import configured_storage, prediction_log
from oracle_jsonl import Journal, utc
from oracle_storage import storage_problem, temporary_file_mode


def format_uptime(seconds):
    minutes = max(0, int(seconds // 60))
    days, remainder = divmod(minutes, 1440)
    return f"{days}d {remainder // 60}h {remainder % 60}m"


def health_rows(asset, kalshi_only=False):
    rows = []
    venues = [("Kalshi", contract_quote(asset))]
    if not kalshi_only:
        venues.insert(0, ("Coinbase", exchange_quote(asset)))
    for venue, quote in venues:
        latency = quote.get("latency", {})
        rows.append({"Venue": venue, "Status": quote["status"], "Last received": timing(quote) or "—",
                     "Samples": latency.get("samples", 0), "Median (ms)": latency.get("median_ms"),
                     "P95 (ms)": latency.get("p95_ms"), "Max (ms)": latency.get("max_ms")})
    return rows


def infrastructure_panel(asset, kalshi_only=False):
    st.subheader("Infrastructure health")
    st.dataframe(pd.DataFrame(health_rows(asset, kalshi_only)), hide_index=True)
    st.caption("Exchange event to server receipt. Up to 512 samples per venue and asset, "
               "since the current connection opened. P95 uses nearest rank.")
    from oracle_contract_ui import show_reference_diagnostics

    st.subheader("Kalshi reference feed")
    show_reference_diagnostics(asset)
    discord_health()
    verification_panel()


@st.fragment(run_every=30)
def verification_panel():
    from oracle_verification import ledger_checks, contract_checks, kalshi_heartbeat_check
    from oracle_contract_service import archive_path, ContractArchive
    from oracle_sql_archive import SqlArchive
    st.subheader("Automatic verification")
    st.caption("Refreshes every 30 seconds while this view is open. Settlement checks run on the collector, not the browser.")
    dsn = configured_storage()
    if not dsn:
        st.info("Prediction storage requires a persistent writable ATLAS_ORACLE_DATA_DIR.")
        return
    if dsn[0] == "jsonl":
        show_soak(dsn[1])
    try:
        workers, activity = prediction_log(dsn).health()
    except (psycopg.Error, OSError, ValueError) as error:
        st.warning(storage_problem(error))
        return
    storage_label = ("Temporary JSONL · may reset" if temporary_file_mode(setting) else "JSONL available"
                     ) if dsn[0] == "jsonl" else "PostgreSQL reachable"
    st.success("Prediction storage · " + storage_label)
    now = datetime.now(timezone.utc)
    checks = ledger_checks(workers, activity, now)
    checks.append(kalshi_heartbeat_check(workers, now))
    root = archive_path(setting)
    if root:
        try:
            if isinstance(root, SqlArchive):
                journals, used_bytes = root.status()
                st.caption(f"PostgreSQL Kalshi archive · {sum(row['records'] for row in journals):,} committed records · {used_bytes / 1048576:.2f} MiB (table and indexes)")
                if journals:
                    st.dataframe(pd.DataFrame(journals).rename(columns={"journal": "Journal", "records": "Records", "latest_write": "Last committed UTC"}), hide_index=True)
            archive = ContractArchive(root)
            checks.extend(contract_checks(archive.confirmed_calls.history(archive.settled(), now), now))
        except (OSError, ValueError, KeyError, TypeError):
            checks.append({"Check": "Official Kalshi call results", "Status": "REVIEW",
                           "Evidence": "Contract archive could not be read"})
    else:
        checks.append({"Check": "Official Kalshi call results", "Status": "NOT CONFIGURED",
                       "Evidence": "Persistent contract archive not configured"})
    st.dataframe(pd.DataFrame(checks), hide_index=True)
    st.caption(f"Last checked: {now:%Y-%m-%d %H:%M:%S} UTC. PASS indicates evidence, not prediction accuracy.")
    summaries = []
    for worker in workers:
        age = (now - worker["heartbeat_at"]).total_seconds()
        summaries.append({"Collector": "Kalshi" if worker["worker_id"].startswith("kalshi:") else "Direction",
                          "Status": "Active" if 0 <= age < 90 else "Heartbeat stale",
                          "Uptime": format_uptime((worker["heartbeat_at"] - worker["started_at"]).total_seconds()),
                          "Last heartbeat UTC": worker["heartbeat_at"],
                          "Healthy assets": worker["successful_assets"]})
    if summaries:
        st.dataframe(pd.DataFrame(summaries), hide_index=True)
    else:
        st.info("No collector heartbeat recorded.")
    if activity:
        st.dataframe(pd.DataFrame(activity).rename(columns={
            "asset": "Asset", "last_prediction": "Last prediction UTC",
            "last_resolution": "Last resolution UTC"}), hide_index=True)
    else:
        st.info("No predictions recorded.")


def show_soak(directory):
    root = Path(directory)
    st.subheader("Continuous reliability monitor")
    try:
        latest = max(root.glob("reliability-*-summary.json"), default=None)
        if latest is None:
            active = max(root.glob("reliability-*.jsonl"), default=None)
            if active:
                at = datetime.fromtimestamp(active.stat().st_mtime, timezone.utc)
                st.caption(f"Soak data last written {at:%Y-%m-%d %H:%M:%S UTC}. No completed summary yet.")
            else:
                st.caption("No soak data on this host.")
            return
        report = json.loads(latest.read_text(encoding="utf-8"))
        st.caption(f"Latest complete window · {report['elapsed_seconds'] / 3600:.2f} hours · "
                   f"sample interval {report['sample_interval_seconds']} s")
        st.dataframe(pd.DataFrame.from_dict(report["assets"], orient="index"))
    except (OSError, ValueError, KeyError):
        st.warning("Reliability summary unavailable.")


def discord_health():
    from atlas_discord import embed
    from discord_delivery import post, webhook_url
    from live_ui import server_opt_in

    url = setting("ATLAS_DISCORD_WEBHOOK_URL")
    root = setting("ATLAS_DISCORD_STATE_DIR") or setting("ATLAS_ORACLE_DATA_DIR")
    now = datetime.now(timezone.utc)
    try:
        if url:
            url = webhook_url(url)
    except ValueError:
        st.error("Discord webhook URL is invalid. Check the server-side secret.")
        return
    try:
        publisher = None
        if root and Path(root, "discord-state.jsonl").is_file():
            state = Journal(Path(root, "discord-state.jsonl"))
            with state.open():
                publisher = state.entries.get("publisher")
        if publisher:
            age = (now - utc(publisher["at"])).total_seconds()
            st.write(f"Discord publisher · {'Active' if age < 90 else 'Heartbeat stale'}")
        else:
            st.info("Discord publisher heartbeat unavailable. Check the collector's webhook and shared state directory.")
        if root and Path(root, "discord-outbox.jsonl").is_file():
            from discord_delivery import delivery_health

            delivery = delivery_health(Path(root))
            a, b = st.columns(2)
            a.metric("Pending Discord notifications", delivery["pending"])
            b.metric("Uncertain Discord deliveries", delivery["uncertain"])
            for label, result in (("Last successful delivery", delivery["success"]),
                                  ("Last failed delivery", delivery["failure"])):
                if result is None:
                    st.caption(f"{label} · No timestamped receipt")
                else:
                    at = datetime.fromtimestamp(result["updated_at"], timezone.utc)
                    receipt = result.get("message_id") or result["status"]
                    st.caption(f"{label} · {at:%Y-%m-%d %H:%M:%S UTC} · {receipt}")
        if not url:
            st.caption("ATLAS_DISCORD_WEBHOOK_URL is absent from this dashboard. An external collector can hold its own secret.")
        enabled = bool(url and root and server_opt_in("ATLAS_DISCORD_ALLOW_TEST"))
        if st.button("Test Discord Connection", disabled=not enabled,
                     help="Requires a webhook secret, shared state directory and operator opt-in on this dashboard."):
            attempt = Journal(Path(root, "discord-test.jsonl"))
            with attempt.open() as stream:
                previous = attempt.entries.get("last", {})
                if previous and (now - utc(previous["at"])).total_seconds() < previous.get("cooldown", 60):
                    st.info("Discord test is cooling down. Try again later.")
                    return
                attempt.append(stream, "last", {"at": now})
            status, cooldown, message_id = post(url, embed("Atlas · Discord connection test",
                                                       "Test requested from Infrastructure health.", "connection-test"))
            attempt.put("last", {"at": now, "cooldown": max(60, cooldown), "status": status, "message_id": message_id}, replace=True)
            if status == "sent":
                st.success(f"Discord accepted the diagnostic. Message ID {message_id}.")
            elif status == "retry":
                st.warning("Discord did not accept the test yet. Rate limit or network retry is required.")
            elif status == "rejected":
                st.error("Discord rejected the test. Verify the webhook and channel permissions.")
            else:
                st.error("Discord delivery could not be confirmed. Check the channel before retrying.")
    except (OSError, ValueError) as error:
        st.error(storage_problem(error))
