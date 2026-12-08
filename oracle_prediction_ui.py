"""Oracle's synchronized candle chart, backtest and recorded forecasts."""

from datetime import datetime, timezone
import sqlite3

import pandas as pd
import streamlit as st

from live_ui import server_opt_in
from oracle_backtest import analyze
from oracle_chart import chart_html
from oracle_feed import CandleFeed, MINUTE
from oracle_log import ForecastLog, configured_log_path
from oracle_model import results

AUTHORIZATION = "ATLAS_COINBASE_AUTHORIZED"


@st.cache_resource
def coinbase_feed():
    return CandleFeed()


@st.cache_data(max_entries=16, show_spinner=False)
def analyze_snapshot(candles):
    return analyze(candles, candles.index[-1] + MINUTE)


@st.cache_resource
def prediction_log(path):
    return ForecastLog(path)


def show_progress(entries, product):
    with st.expander("Prediction log", expanded=True):
        if not entries:
            st.caption("Record a forecast to start tracking Oracle’s live results.")
            return
        stats = results(entries)
        a, b, c = st.columns(3)
        a.metric("Recorded", len(entries))
        b.metric("Resolved", stats["count"])
        c.metric("Pending", sum(entry["status"] == "pending" for entry in entries))
        a, b = st.columns(2)
        a.metric("Observed accuracy", f"{stats['accuracy']:.1%}" if stats["count"] else "—")
        b.metric("Observed Brier", f"{stats['brier']:.4f}" if stats["count"] else "—")
        history = pd.DataFrame(entries)
        resolved = history.loc[history.status.eq("resolved")].copy()
        if len(resolved) >= 2:
            resolved["Target UTC"] = pd.to_datetime(resolved.target, utc=True)
            resolved["Accuracy"] = resolved.p_up.ge(.5).eq(resolved.outcome.eq(1)).expanding().mean()
            resolved["Brier score"] = resolved.p_up.sub(resolved.outcome).pow(2).expanding().mean()
            st.line_chart(resolved, x="Target UTC", y=["Accuracy", "Brier score"])
            st.caption("Cumulative scores from resolved live forecasts. Lower Brier is better.")
        st.dataframe(history.tail(100).iloc[::-1], hide_index=True)
        st.download_button("Export prediction log CSV", history.to_csv(index=False),
                           f"oracle-{product}-prediction-log.csv", "text/csv")


@st.fragment(run_every="10s")
def prediction_panel(asset):
    st.markdown("#### Oracle crypto chart")
    product = f"{asset}-USD"
    # Keep earlier Yahoo observations isolated from Coinbase reference outcomes.
    reference = f"Coinbase · {product}"
    observations = None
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
                observations = feed.candles.Close, now
            model, report, problem = analyze_snapshot(feed.candles)
            if not feed.fresh(now) or feed.error:
                model, problem = None, "Forecast paused until the feed returns fresh candles."
            st.iframe(chart_html(feed.candles, model), height=380,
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
    manual = bool(model) and st.button("Record this research forecast", disabled=auto)
    try:
        log = prediction_log(configured_log_path())
        if observations is not None:
            log.settle(reference, *observations)
        if model and (auto or manual):
            saved = log.save(reference, model)
            if manual:
                if saved:
                    st.success("Research forecast recorded.")
                else:
                    st.info("A recorded forecast already covers this interval.")
        entries = log.history(reference)
    except (OSError, sqlite3.Error):
        st.warning("Prediction log storage is unavailable. Refresh to retry.")
    else:
        show_progress(entries, product)
    st.caption("The log is shared on this app instance. Automatic recording runs while the "
               "selected asset is open and recording is enabled.")
