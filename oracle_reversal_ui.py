"""Crimson Protocol reversal observations using the current forecast stream."""

from math import expm1

import pandas as pd
import streamlit as st

from oracle_reversal import HORIZONS, Radar


def update_reversal(terms, estimate, now):
    radar = st.session_state.get("oracle_reversal_radar")
    if radar is None:
        radar = st.session_state["oracle_reversal_radar"] = Radar()
    ticker = terms.ticker if terms else None
    reading = radar.update(ticker, estimate, now.timestamp())
    history = st.session_state.get("oracle_reversal_timeline", {})
    events = history.get("events", []) if history.get("ticker") == ticker else []
    p = reading.get("probability_yes")
    if reading.get("event") and p is not None:
        events = [*events[-29:], {"stamp": reading["stamp"], "yes": p, "event": reading["event"],
                                  "state": reading["state"], "dominant": reading["dominant"]}]
    st.session_state["oracle_reversal_timeline"] = {"ticker": ticker, "events": events}
    return reading


def reversal_summary(reading, now):
    state = reading["state"]
    last = st.session_state["oracle_reversal_timeline"]["events"]
    if (reading.get("probability_yes") is not None and last and last[-1]["event"] == "confirmed"
            and reading.get("dominant") == last[-1].get("dominant")
            and 0 <= now.timestamp() - last[-1]["stamp"] <= 20
            and not state.startswith(("Potential", "Confirmed"))):
        seconds = int(now.timestamp() - last[-1]["stamp"])
        state = f"{last[-1]['state']} · {seconds}s ago"
    color = ("orange" if state.startswith("Potential") or "weakening" in state else
             "violet" if state.startswith("Confirmed") else "gray")
    st.badge("Forecast reversal · " + state, color=color)
    details = []
    if reading.get("velocity") is not None:
        details.append(f"YES odds {100 * reading['velocity']:+.1f} pts/s")
    index_change = reading.get("measured", {}).get("5-second return")
    if index_change is not None:
        details.append(f"CF index {100 * expm1(index_change):+.2f}% over 5s")
    if details:
        st.caption(" · ".join(details))


def reversal_panel(reading):
    radar = st.session_state["oracle_reversal_radar"]
    with st.expander("Oracle Reversal Radar"):
        st.write(reading["state"])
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
        pre = reading.get("pre_reversal") or {}
        if pre.get("score"):
            st.caption(f"Pre-reversal score {pre['score']:.2f}"
                       + (f" · target {pre['target_side']}" if pre.get("target_side") else ""))
        bocpd = reading.get("bocpd") or {}
        if bocpd.get("changepoint_probability") is not None:
            st.caption(f"Changepoint probability {bocpd['changepoint_probability']:.2f}")
        if reading["structure"]:
            st.write(reading["structure"])
        if reading["measured"]:
            st.dataframe(pd.DataFrame(reading["measured"].items(), columns=["Measured signal", "Value"]), hide_index=True)
        if st.checkbox("Show reversal markers", key="oracle_reversal_markers"):
            import altair as alt

            events = st.session_state["oracle_reversal_timeline"]["events"]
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
                   ". A confirmed flip describes Oracle’s settlement forecast. Price and Kalshi quotes can move differently.")
