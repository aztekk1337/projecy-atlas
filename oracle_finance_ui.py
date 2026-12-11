"""Finance scanner for Kalshi markets with distinct settlement methodologies."""

import pandas as pd
import streamlit as st

from live_data import timestamp
from live_ui import server_opt_in
from market_dashboard import cents, countdown
from oracle_finance import FinanceFeed, quote_status
from oracle_jsonl import utc_now


@st.cache_resource
def finance_feed():
    return FinanceFeed()


@st.cache_data(ttl=1800, show_spinner=False)
def catalog():
    return finance_feed().catalog()


@st.cache_data(ttl=15, show_spinner=False, max_entries=64)
def snapshot(series):
    return finance_feed().snapshot(series)


@st.cache_data(ttl=60, show_spinner=False, max_entries=32)
def recent_results(series):
    return finance_feed().recent_results(series)


def finance_panel():
    st.header("Finance 15-minute scanner")
    if not server_opt_in("ATLAS_KALSHI_AUTHORIZED"):
        st.info("Kalshi market-data authorization is disabled on this server.")
        return
    rows, error = catalog()
    if error:
        st.warning(error)
        if st.button("Retry finance catalog"):
            catalog.clear()
            st.rerun()
        return
    if not rows:
        st.info("Kalshi currently lists no eligible finance series.")
        return
    group = st.selectbox("Finance category", tuple(dict.fromkeys(row.group for row in rows)))
    series = st.selectbox("Finance series", [row for row in rows if row.group == group],
                          format_func=lambda row: row.title)
    selected_finance(series)
    with st.expander("Recent official results"):
        if st.toggle("Load official results", key="oracle_finance_results"):
            results, error = recent_results(series)
            if error:
                st.warning(error)
            elif results:
                st.dataframe(pd.DataFrame(results), hide_index=True)
            else:
                st.caption("No verified results returned in this series snapshot.")


@st.fragment(run_every="15s")
def selected_finance(series):
    rows, error = snapshot(series)
    now = utc_now()
    if error:
        st.warning(error)
        return
    active = [row for row in rows if quote_status(row, now) != "Expired"]
    if not active:
        st.info("No currently open 15-minute contract was returned for this series.")
        if series.sources:
            st.caption("Official series sources · " + ", ".join(series.sources))
        return
    by_ticker = {row["ticker"]: row for row in active}
    selected = (st.selectbox("Active contract", list(by_ticker), key=f"finance-contract:{series.ticker}")
                if len(active) > 1 else active[0]["ticker"])
    current = by_ticker[selected]
    status = quote_status(current, now)
    a, b = st.columns(2)
    a.metric("Time left", countdown(current["close"], now.timestamp()))
    strike = current.get("floor_strike")
    b.metric("Kalshi strike", f"{strike:,.9g}" if strike is not None else "Unavailable")
    observed = timestamp(current["observed"])
    clock = observed.strftime("%H:%M:%S UTC") if observed else "Unavailable"
    st.caption(f"{current['ticker']} · {status} · Retrieved {clock} · Refreshes about every 15s")
    if status == "REST snapshot":
        yes, no = st.columns(2)
        yes.metric("YES bid / ask", f"{cents(current['yes_bid'])} / {cents(current['yes_ask'])}")
        no.metric("NO bid / ask", f"{cents(current['no_bid'])} / {cents(current['no_ask'])}")
        if current["mid"] is not None:
            st.caption(f"Kalshi YES midpoint {current['mid']:.1%} · Market quote")
    st.info("Oracle forecast unavailable for this finance settlement method.")
    with st.expander("Official sources and rules"):
        if series.sources:
            st.caption("Kalshi lists " + ", ".join(series.sources))
        st.write(current["rules"] or "Primary rules unavailable.")
        if current["secondary_rules"]:
            st.write(current["secondary_rules"])
