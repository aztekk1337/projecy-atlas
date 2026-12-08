"""Oracle's synchronized candle chart, backtest and session observations."""

from datetime import datetime, timezone

import pandas as pd
import streamlit as st

from live_ui import server_opt_in
from oracle_backtest import analyze
from oracle_chart import chart_html
from oracle_feed import CandleFeed, MINUTE
from oracle_model import record, resolve, results

AUTHORIZATION = "ATLAS_COINBASE_AUTHORIZED"


@st.cache_resource
def coinbase_feed():
    return CandleFeed()


@st.cache_data(max_entries=16, show_spinner=False)
def analyze_snapshot(candles):
    return analyze(candles, candles.index[-1] + MINUTE)


@st.fragment(run_every="1s")
def prediction_panel(asset):
    st.markdown("#### Oracle crypto chart")
    product = f"{asset}-USD"
    # Keep earlier Yahoo observations isolated from Coinbase reference outcomes.
    reference = f"Coinbase · {product}"
    log = st.session_state.setdefault("oracle_prediction_log", [])
    model, report = None, None
    if not server_opt_in(AUTHORIZATION):
        problem = "Coinbase Exchange feed disabled. Server-side data-use authorization is required."
    else:
        feed = coinbase_feed().snapshot(asset)
        now = pd.Timestamp(datetime.now(timezone.utc))
        st.caption(f"Coinbase Exchange · {product} · closed 1-minute USD candles · UTC")
        if feed.observed is not None:
            st.caption(f"Last successful refresh · {feed.observed:%Y-%m-%d %H:%M:%S} UTC")
        if feed.error:
            st.warning(f"Feed interrupted ({feed.error}). Next retry eligible at "
                       f"{feed.retry_at:%H:%M:%S} UTC. Displayed candles may be old.")
        problem = "Waiting for completed candles."
        if not feed.candles.empty:
            if not feed.error and feed.fresh(now):
                resolve(log, reference, feed.candles.Close, now)
            model, report, problem = analyze_snapshot(feed.candles)
            if not feed.fresh(now) or feed.error:
                model, problem = None, "Forecast paused until the feed returns fresh candles."
            st.iframe(chart_html(feed.candles, model, asset=asset), height=400,
                      alt=f"{product} candlestick chart with Oracle forecast")
            latest = feed.candles.index[-1] + MINUTE
            st.caption(f"Latest displayed close · {latest:%Y-%m-%d %H:%M} UTC")
    a, b = st.columns(2)
    a.metric("Reference UP probability", f"{model['p_up']:.1%}" if model else "—")
    b.metric("Reference NOT UP probability", f"{1-model['p_up']:.1%}" if model else "—")
    auto = st.toggle("Automatically record research predictions", key="oracle_record_auto",
                     disabled=not bool(model))
    if model:
        st.caption(f"${model['reference']:,.6g} at {model['at']} · target {model['target']} · "
                   f"{report['candidate']}")
        if auto and len(log) < 1000:
            record(log, reference, model)
        if st.button("Record this research forecast", disabled=auto or len(log) >= 1000):
            if record(log, reference, model):
                st.success("Research forecast recorded.")
            else:
                st.info("A recorded forecast already covers this interval.")
    else:
        st.info(problem)
    st.caption("Oracle estimates whether the Coinbase USD close rises over 15 minutes. "
               "Kalshi contracts use their own settlement methodology.")

    if report:
        with st.expander("Walk-forward backtest", expanded=True):
            st.caption(f"{report['training']} initial windows, {report['validation']} model-selection "
                       f"windows, and {report['holdout']} later evaluation windows. Outcomes are "
                       "non-overlapping. Models refit on earlier resolved windows.")
            st.dataframe(report["scores"].style.format({"Brier": "{:.4f}", "Accuracy": "{:.1%}"}))
            st.caption("Lower Brier is better. This rolling sample measures historical performance.")
            st.download_button("Export backtest CSV", report["observations"].to_csv(index=False),
                               f"oracle-{product}-backtest.csv", "text/csv")
    selected_log = [entry for entry in log if entry["asset"] == reference]
    if selected_log:
        stats = results(selected_log)
        with st.expander("Recorded forecasts"):
            a, b = st.columns(2)
            a.metric("Recorded forecasts", len(selected_log))
            b.metric("Resolved references", stats["count"])
            if stats["count"]:
                st.write(f"Observed accuracy {stats['accuracy']:.1%} · Brier {stats['brier']:.3f}")
            st.dataframe(pd.DataFrame(list(reversed(selected_log[-100:]))), hide_index=True)
    if log:
        st.download_button("Export session forecasts CSV", pd.DataFrame(log).to_csv(index=False),
                           "oracle_research.csv", "text/csv")
    if len(log) >= 1000:
        st.warning("Session log is full. Export it before starting a new session.")
