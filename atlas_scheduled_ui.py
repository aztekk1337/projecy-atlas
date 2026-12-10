"""Display separately timestamped scheduled state from Atlas's public state branch."""

import json
from urllib.error import URLError
from urllib.request import urlopen

import pandas as pd
import streamlit as st

STATE = "https://raw.githubusercontent.com/aztekk1337/projecy-atlas/atlas-kalshi-state/"


@st.cache_data(ttl=60, show_spinner=False)
def scheduled_summary():
    try:
        with urlopen(STATE + "summary.json", timeout=4) as response:
            encoded = response.read(1_000_001)
        if len(encoded) <= 1_000_000:
            return json.loads(encoded)
    except (URLError, OSError, ValueError):
        return None


def scheduled_panel(asset):
    summary = scheduled_summary()
    if not summary:
        st.caption("Scheduled GitHub Actions research state is unavailable.")
        return
    with st.expander("Scheduled Kalshi research · GitHub Actions"):
        st.caption("Best-effort scans are requested at :07, :22, :37 and :52 UTC. Scheduling can be delayed.")
        st.write(f"Last successful scan {summary['last_successful_scan'] or '—'} · {summary['health']}")
        if not summary["publication_enabled"]:
            st.info("Health-only mode. Publishing research rows requires market-data authorization.")
            return
        latest = next((row for row in summary["latest"] if row["asset"] == asset), None)
        if latest:
            st.caption(f"{latest['ticker']} · issued {latest['as_of']} · expires {latest['close']}")
            probability = latest["probability_yes"]
            st.write(f"{latest['call']} · YES {probability:.1%} · NO {1 - probability:.1%}"
                     if probability is not None else "ABSTAIN · no eligible probability")
            if latest.get("official_result"):
                st.caption(f"Official settlement {latest['official_result'].upper()}")
        performance = [row for row in summary["performance"] if row["asset"] == asset]
        if performance:
            st.dataframe(pd.DataFrame(performance), hide_index=True)
        paper = summary["paper"]
        st.caption(f"Simulation only · Cash ${paper['cash']} · Realized P&L ${paper['realized']} · "
                   f"Open contract cost ${paper['open_cost']}")
        if paper.get("curve"):
            st.caption("Realized P&L from finalized simulated positions. Open positions are carried at cost.")
            st.line_chart(pd.DataFrame(paper["curve"]).assign(
                settled_at=lambda frame: pd.to_datetime(frame["settled_at"], utc=True)),
                x="settled_at", y="realized_pnl")
        if summary.get("history"):
            st.dataframe(pd.DataFrame([row for row in summary["history"] if row["asset"] == asset]),
                         hide_index=True)
