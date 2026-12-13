"""Read-only Quant V3 dashboards. Research stays separate from official forecasts."""

import pandas as pd
import streamlit as st

from market_dashboard import setting
from oracle_contract_service import archive_path
from oracle_contract_ui import contract_archive
from oracle_quant_capture import QuantArchive, paired_quotes
from oracle_quant_adapter import LIVE_VERSION
from oracle_multi_signal import VERSION as MULTI_SIGNAL_VERSION


@st.cache_resource
def quant_archive(root):
    from oracle_sql_archive import SqlArchive
    if isinstance(root, SqlArchive):
        contract_archive(root)  # Initialize the shared schema once when allowed.
    return QuantArchive(root)


def quant_panel(asset):
    st.header("Quant V3 Model Laboratory")
    st.caption("Research only · Existing Oracle remains the production model")
    with st.expander("Model registry"):
        st.write("Production champion · Oracle V2 validated checkpoints")
        st.write(f"{LIVE_VERSION} · Conditional Gaussian settlement · Research only")
        st.write(f"{MULTI_SIGNAL_VERSION} · Logistic, boosting and ensemble · Offline settlement challengers")
        st.write("midpoint-ridge-v1, midpoint-boosting-v1 · Quote challengers · Offline evaluation")
    view = st.radio("Research view", ["Settlement intelligence", "Quote forecasting", "Market replay", "Coinbase proxy history"],
                    horizontal=True)
    root = archive_path(setting)
    if not root:
        st.info("Configure PostgreSQL or a persistent Oracle data directory for collector research records.")
        return
    archive = quant_archive(root)
    try:
        forecasts = [row for row in archive.forecasts.values() if row["asset"] == asset]
        contracts = contract_archive(root)
        outcomes = contracts.settled()
        if view == "Coinbase proxy history":
            st.caption("Unvalidated Coinbase USD research. Actual results come from Kalshi.")
            experiments = [row for row in contracts.experiments.values() if row["asset"] == asset]
            if not experiments:
                st.info("No Coinbase proxy estimates are recorded.")
                return
            table = pd.DataFrame([{**row, "official_result": outcomes.get(row["ticker"], {}).get("result")}
                                  for row in experiments[-250:]])
            st.dataframe(table[["ticker", "as_of", "checkpoint", "coinbase_close",
                                "probability_yes", "official_result"]], hide_index=True)
            return
        if view == "Quote forecasting":
            samples = [row for row in archive.quotes.values() if row["asset"] == asset]
            st.subheader("Kalshi midpoint research")
            st.caption("Midpoint forecasts have their own targets and validation. Quoted prices may not be executable.")
            st.write(f"{len(samples):,} timestamped book samples")
            st.dataframe(pd.DataFrame([
                {"Horizon (seconds)": horizon, "Eligible contracts": sum(1 for _ in paired_quotes(samples, asset, horizon))}
                for horizon in (1, 5, 10, 30, 60)
            ]), hide_index=True)
            st.info("Run a frozen offline evaluation before interpreting midpoint forecast performance.")
            return
        if not forecasts:
            st.info("Waiting for authorized, aligned reference-index observations from the collector.")
        elif view == "Settlement intelligence":
            row = forecasts[-1]
            st.caption(f"{row['ticker']} · {row['as_of']} · {row['model_version']}")
            a, b, c = st.columns(3)
            a.metric("Official target", row["target"])
            b.metric("Model YES (research)", f"{row['probability_yes']:.1%}")
            c.metric("Required remaining average", f"{row['required_average']:.{row['precision']}f}")
            st.write(f"{row['observed_count']}/60 official-window observations · "
                     f"Conditional 90% index range {row['low_90']:,.4f}–{row['high_90']:,.4f}")
            st.caption("This is a conditional model interval. Coverage has not been independently validated.")
        else:
            st.subheader("Recorded checkpoint replay")
            table = pd.DataFrame([{**row, "official_result": outcomes.get(row["ticker"], {}).get("result")}
                                  for row in forecasts[-250:]])
            st.dataframe(table[["ticker", "as_of", "checkpoint", "probability_yes", "official_result"]], hide_index=True)
        st.caption(f"{sum(bool(row.get('multi_signal')) for row in forecasts):,} checkpoints with recorded multi-signal inputs.")
        coverage = [row for row in archive.coverage.values() if row["asset"] == asset]
        if coverage:
            st.caption("Latest recorded abstention: " + coverage[-1]["reason"])
    except (OSError, ValueError):
        st.error("Research storage is unavailable. Check the collector volume and journal integrity.")
