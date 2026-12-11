"""Crimson Protocol reversal observations using the current forecast stream."""

import pandas as pd
import streamlit as st

from oracle_reversal import HORIZONS, Radar


def reversal_panel(terms, estimate, now):
    radar = st.session_state.get("oracle_reversal_radar")
    if radar is None:
        radar = st.session_state["oracle_reversal_radar"] = Radar()
    reading = radar.update(terms.ticker, estimate, now.timestamp())
    st.caption(f"Reversal Radar · {reading['state']}")
    with st.expander("Oracle Reversal Radar"):
        p = reading.get("probability_yes")
        if p is None:
            st.info("Waiting for a fresh official-index forecast.")
            return
        st.write(f"YES **{p:.1%}** · NO **{1-p:.1%}**")
        if reading["velocity"] is not None:
            st.caption(f"YES velocity {100 * reading['velocity']:+.2f} percentage points/s")
        if reading["acceleration"] is not None:
            st.caption(f"YES acceleration {100 * reading['acceleration']:+.2f} percentage points/s²")
        st.caption(f"Directional CUSUM {100 * reading['cusum']:+.2f} points")
        if reading["confirming"]:
            st.caption("Oppose the prior call · " + ", ".join(reading["confirming"]))
        if reading["conflicting"]:
            st.caption("Support the prior call · " + ", ".join(reading["conflicting"]))
        if reading["sign_changes"]:
            st.caption("Market factor sign changed · " + ", ".join(reading["sign_changes"]))
        if reading["cvd_divergence"]:
            st.caption("The five-second index move and signed Kalshi trade volume point in opposite directions.")
        if reading["structure"]:
            st.write(reading["structure"])
        if reading["measured"]:
            st.dataframe(pd.DataFrame(reading["measured"].items(), columns=["Measured signal", "Value"]), hide_index=True)
        if st.checkbox("Show reversal markers", key="oracle_reversal_markers"):
            import altair as alt

            key = "oracle_reversal_timeline"
            history = st.session_state.get(key, {})
            events = history.get("events", []) if history.get("ticker") == terms.ticker else []
            if reading["event"]:
                events = [*events[-29:], {"stamp": reading["stamp"], "yes": p, "event": reading["event"]}]
            st.session_state[key] = {"ticker": terms.ticker, "events": events}
            series = pd.DataFrame(list(radar.samples), columns=["stamp", "yes"])
            line = alt.Chart(series).mark_line().encode(x="stamp:Q", y="yes:Q")
            if events:
                markers = alt.Chart(pd.DataFrame(events)).mark_point(filled=True, size=90).encode(
                    x=alt.X("stamp:Q", title="Reference timestamp (UTC epoch seconds)"),
                    y=alt.Y("yes:Q", title="YES probability"), color="event:N", tooltip=["event:N", "yes:Q"])
                line = line + markers
            st.altair_chart(line, width="stretch")
        st.caption("Validated reversal probabilities unavailable at " +
                   ", ".join(f"{seconds}s" if seconds < 60 else f"{seconds // 60}m" for seconds in HORIZONS) +
                   ". A confirmed flip describes Oracle’s forecast direction.")
