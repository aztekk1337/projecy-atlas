"""Operator-facing status with sanitized connection and collector telemetry."""

from datetime import datetime, timezone

import pandas as pd
import psycopg
import streamlit as st

from market_dashboard import contract_quote, exchange_quote, timing
from oracle_prediction_ui import configured_storage, prediction_log


def format_uptime(seconds):
    minutes = max(0, int(seconds // 60))
    days, remainder = divmod(minutes, 1440)
    return f"{days}d {remainder // 60}h {remainder % 60}m"


def health_rows(asset):
    rows = []
    for venue, quote in (("Coinbase", exchange_quote(asset)), ("Kalshi", contract_quote(asset))):
        latency = quote.get("latency", {})
        rows.append({"Venue": venue, "Status": quote["status"], "Last received": timing(quote) or "—",
                     "Samples": latency.get("samples", 0), "Median (ms)": latency.get("median_ms"),
                     "P95 (ms)": latency.get("p95_ms"), "Max (ms)": latency.get("max_ms")})
    return rows


@st.fragment(run_every="5s")
def infrastructure_panel(asset):
    st.subheader("Infrastructure health")
    st.dataframe(pd.DataFrame(health_rows(asset)), hide_index=True)
    st.caption("Exchange event to server receipt. Up to 512 samples per venue and asset, "
               "since the current connection opened. P95 uses nearest rank.")
    dsn = configured_storage()
    if not dsn:
        st.info("Prediction storage · not configured")
        return
    try:
        workers, activity = prediction_log(dsn).health()
    except (psycopg.Error, OSError, ValueError):
        st.warning("Prediction storage · unavailable")
        return
    st.success("Prediction storage · " + ("JSONL available" if dsn[0] == "jsonl" else "PostgreSQL reachable"))
    now = datetime.now(timezone.utc)
    summaries = []
    for worker in workers:
        age = (now - worker["heartbeat_at"]).total_seconds()
        summaries.append({"Collector": "Active" if age < 90 else "Heartbeat stale",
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
