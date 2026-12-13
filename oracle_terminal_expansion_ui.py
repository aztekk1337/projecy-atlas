"""Read-only terminal views for executed flow, shocks and original calls."""

import pandas as pd
import streamlit as st

from live_ui import server_opt_in
from oracle_jsonl import utc, utc_now
from oracle_microflow import shock_events


@st.cache_data(ttl=300, show_spinner=False, max_entries=1)
def intel_snapshot():
    from oracle_live_intel import collect

    now = utc_now()
    return now, collect(now)


def live_intel_panel():
    st.header("Live Intel")
    if not server_opt_in("ATLAS_LIVE_INTEL_AUTHORIZED"):
        st.info("Official announcement feeds are disabled by server configuration.")
        return
    at, (announcements, releases, errors) = intel_snapshot()
    st.caption(f"Official publisher feeds · Retrieved {at:%H:%M:%S UTC} · Research context")
    if releases:
        st.subheader("Scheduled U.S. releases")
        st.dataframe(pd.DataFrame(releases), hide_index=True)
    if announcements:
        st.subheader("Official announcements")
        st.dataframe(pd.DataFrame(announcements), hide_index=True)
    if errors:
        st.caption("Unavailable feeds · " + ", ".join(errors))
    if not announcements and not releases:
        st.info("No eligible items are available in this retrieval.")
    st.caption("Headlines and calendar events have no forecast contribution.")


def terminal_flow_panel(asset, quote, micro, now):
    if not server_opt_in("ATLAS_MICROFLOW_SHADOW"):
        return
    with st.expander("Micro-Flow"):
        if micro and 0 <= now.timestamp() - micro["source"] <= 3:
            bars = micro["bars"]
            observed = sum(b["quality"] == "observed" for b in bars)
            empty = sum(b["quality"] == "empty" for b in bars)
            st.caption(f"Kalshi executed YES-price candles · 600 completed seconds · {observed} with prints · {empty} verified empty · "
                       f"{len(bars)-observed-empty} missing or unverified")
            signals = micro["features"]
            if signals:
                st.caption(f"Body acceleration {signals['body_acceleration']:+.4g} · "
                           f"Directional streak {signals['streak']:+d} · Last candle {signals['volume']:g} contracts")
                for label in (signals["wick"], "Possible momentum exhaustion" if signals["exhaustion"] else None,
                              signals["structure"]):
                    if label:
                        st.caption(label)
            if st.toggle("Show one-second candlesticks", key="atlas_micro_chart"):
                from oracle_terminal import micro_chart

                micro_chart(asset, quote["contract"]["ticker"], micro)
        else:
            st.caption("No fresh executed-trade tape. Enable the authorized Leviathan feed.")
    with st.expander("Market Shock Radar"):
        events = shock_events(quote, micro, now.timestamp())
        if not events:
            st.caption("No rule-based warning from available inputs.")
        for event in events:
            st.write(f"**{event['label']}** · {event['evidence']}")
        st.caption("Heuristic observations. Liquidation-cascade and flash-crash classification are unavailable.")


def opening_card(terms, quant=None, contracts=None, sql_view=None):
    from oracle_quant_adapter import LIVE_VERSION

    key = f"{terms.ticker}:15m:{LIVE_VERSION}"
    if sql_view is not None:
        status, data = sql_view
        row = data["opening"] if data is not None else None
    else:
        with quant.forecasts.open():
            row = quant.forecasts.entries.get(key)
    with st.expander("Original contract forecast"):
        if not row:
            if sql_view is not None and data is None:
                st.caption("Syncing opening forecast…" if status == "loading" else "Opening forecast archive unavailable.")
            else:
                st.caption("No opening checkpoint recorded for this contract.")
            return
        p = row["probability_yes"]
        issued = utc(row["as_of"])
        st.write(f"YES **{p:.1%}** · NO **{1-p:.1%}**")
        st.caption(f"Issued {issued:%H:%M:%S UTC} · {row['model_version']}")
        if sql_view is not None:
            official = data["settlement"]
        else:
            with contracts.settlements.open():
                official = contracts.settlements.entries.get(terms.ticker)
        if official:
            st.caption(f"Official outcome · {official['result'].upper()}")
