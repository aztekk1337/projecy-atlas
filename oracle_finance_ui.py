"""Finance scanner for Kalshi markets with distinct settlement methodologies."""

from pathlib import Path
import json

import pandas as pd
import streamlit as st

from atlas_market_nav import remember_choice, selection
from live_data import SERIES, timestamp
from live_ui import server_opt_in
from market_dashboard import cents, countdown, setting
from oracle_finance import FinanceFeed, quote_status, settlement_adapter
from oracle_jsonl import utc_now


@st.cache_resource
def finance_feed():
    return FinanceFeed()


@st.cache_resource(ttl=1800, show_spinner=False)
def catalog():
    # Share only immutable rows. A reloaded FinanceSeries class cannot be pickled reliably.
    rows, error = finance_feed().catalog()
    return tuple(rows), error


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
    groups = list(dict.fromkeys(row.group for row in rows))
    group = st.selectbox("Finance category", groups, index=selection("atlas_finance_group", groups),
                         key="atlas_finance_group_widget", filter_mode=None, on_change=remember_choice,
                         args=("atlas_finance_group", "atlas_finance_group_widget"))
    by_ticker = {row.ticker: row for row in rows if row.group == group}
    tickers = list(by_ticker)
    chosen = st.selectbox("Finance series", tickers, index=selection("atlas_finance", tickers),
                          format_func=lambda ticker: by_ticker[ticker].title, key="atlas_finance_series_widget", filter_mode=None,
                          on_change=remember_choice, args=("atlas_finance", "atlas_finance_series_widget"))
    series = by_ticker[chosen]
    selected_finance(series)
    monitor_status(series)
    with st.expander("Recent official results"):
        if st.toggle("Load official results", key="oracle_finance_results"):
            results, error = recent_results(series)
            if error:
                st.warning(error)
            elif results:
                st.dataframe(pd.DataFrame(results), hide_index=True)
            else:
                st.caption("No verified results returned in this series snapshot.")

@st.cache_resource(ttl=1800, show_spinner=False)
def additional_catalog():
    rows, error = finance_feed().catalog("Crypto")
    return tuple(rows), error


def additional_crypto_panel():
    if not server_opt_in("ATLAS_KALSHI_AUTHORIZED"):
        st.info("Kalshi market-data authorization is disabled on this server.")
        return
    rows, error = additional_catalog()
    if error:
        st.warning(error)
        return
    additional = {row.ticker: row for row in rows if row.ticker not in SERIES.values()}
    if not additional:
        st.caption("No additional 15-minute crypto series returned.")
        return
    ticker = st.selectbox("Additional series", list(additional), format_func=lambda key: additional[key].title,
                          key="atlas_additional_crypto", filter_mode=None)
    selected_finance(additional[ticker])


@st.cache_data(ttl=20, show_spinner=False, max_entries=32)
def book_snapshot(series, ticker):
    return finance_feed().orderbook(series, ticker)


@st.cache_data(ttl=20, show_spinner=False, max_entries=4)
def finance_monitor_state(path):
    try:
        with Path(path).open("rb") as stream:
            raw = stream.read(100_001)
        return json.loads(raw) if len(raw) <= 100_000 else {}
    except (OSError, ValueError):
        return {}


def monitor_status(series):
    root = setting("ATLAS_ORACLE_CONTRACT_DATA_DIR") or setting("ATLAS_ORACLE_DATA_DIR")
    if root:
        state = finance_monitor_state(Path(root) / "finance-monitor.json")
        if isinstance(state, dict) and (row := state.get(series.ticker)):
            last = timestamp(row.get("at"))
            age = (utc_now() - last).total_seconds() if last else None
            status = row["status"] if age is not None and 0 <= age <= 180 else "Stale status"
            st.caption(f"Background scan · {row['at']} · {status} · {row['active']} open at scan")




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
    selected = (st.selectbox("Active contract", list(by_ticker), key=f"finance-contract:{series.ticker}", filter_mode=None)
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
    adapter = settlement_adapter(series, current)
    opened, closed = timestamp(current["open"]), timestamp(current["close"])
    if opened and closed:
        st.caption(f"Contract window · {opened:%H:%M}–{closed:%H:%M} UTC")
    if status == "REST snapshot" and current["mid"] is not None:
        store = st.session_state.get("atlas_selected_quote_chart", {})
        history = store.get("points", []) if store.get("ticker") == current["ticker"] else []
        if observed and (not history or observed > history[-1]["Time"]):
            history = [*history[-59:], {"Time": observed, "YES midpoint": current["mid"]}]
        st.session_state["atlas_selected_quote_chart"] = {"ticker": current["ticker"], "points": history}
        if len(history) > 1:
            with st.expander("Kalshi quote chart"):
                st.caption("Observed REST midpoints for this contract in this session.")
                st.line_chart(pd.DataFrame(history), x="Time", y="YES midpoint", height=165)
    with st.expander("Kalshi order book"):
        if st.toggle("Load order-book snapshot", key=f"atlas_finance_book:{series.ticker}"):
            data, error = book_snapshot(series, current["ticker"])
            if error:
                st.warning(error)
            elif data:
                st.caption(f"REST top-quote size · YES bid {data['yes_bid_size']:g} contracts · "
                           f"YES ask {data['yes_ask_size']:g} contracts")
            else:
                st.caption("No two-sided order book usable in this snapshot.")
    st.info(f"Oracle forecast unavailable · {adapter['reference']}.")
    st.caption(f"Settlement method · {adapter['method']}")
    with st.expander("Official sources and rules"):
        if series.sources:
            st.caption("Kalshi lists " + ", ".join(series.sources))
        st.write(current["rules"] or "Primary rules unavailable.")
        if current["secondary_rules"]:
            st.write(current["secondary_rules"])
