"""Oracle's synchronized chart, live performance ledger and separate backtest."""

import os
from threading import Thread

import psycopg
import streamlit as st

from live_ui import server_opt_in
from oracle_backtest import analyze
from oracle_chart import chart_html
from oracle_collector import AUTHORIZATION, DATABASE, collect, run_forever, utc_now
from oracle_feed import CandleFeed, HISTORY, MINUTE
from oracle_log import ForecastLog
from oracle_performance import performance_frame, render_performance


@st.cache_resource
def coinbase_feed():
    return CandleFeed()


@st.cache_data(max_entries=16, show_spinner=False)
def analyze_snapshot(candles):
    return analyze(candles, candles.index[-1] + MINUTE)


@st.cache_resource
def prediction_log(dsn):
    return ForecastLog(dsn)


@st.cache_resource
def start_collector(dsn, _log, _feed):
    worker = Thread(target=run_forever, args=(_log, _feed), daemon=True,
                    name="oracle-collector")
    worker.start()
    return worker


def configured_database():
    dsn = os.environ.get(DATABASE)
    if dsn is None:
        try:
            dsn = st.secrets.get(DATABASE)
        except (FileNotFoundError, KeyError):
            return None
    return dsn if isinstance(dsn, str) and dsn.strip() else None


def backtest(report, product):
    if not report:
        return
    with st.expander("Walk-forward backtest"):
        st.caption(f"{report['training']} initial windows, {report['validation']} selection windows "
                   f"and {report['holdout']} later evaluation windows. Earlier resolved outcomes "
                   "train each fit. These historical results are separate from the live ledger.")
        st.dataframe(report["scores"].style.format({"Brier": "{:.4f}", "Accuracy": "{:.1%}"}))
        st.download_button("Export backtest CSV", report["observations"].to_csv(index=False),
                           f"oracle-{product}-backtest.csv", "text/csv")


@st.cache_data(ttl=2, max_entries=24, show_spinner=False)
def ledger_history(dsn, asset, full, _log):
    if full:
        return _log.history(asset), _log.failures(asset)
    return _log.history(asset, utc_now() - 180 * MINUTE), []


@st.cache_data(ttl=5, max_entries=24, show_spinner=False)
def publish_snapshot(dsn, asset, observed, retry_at, _log, _snapshot, _analysis):
    return collect(_log, asset, _snapshot, _analysis)


@st.fragment(run_every="1s")
def prediction_panel(asset):
    product = f"{asset}-USD"
    view = st.radio("Oracle view", ["Live chart", "Performance & prediction log"],
                    horizontal=True, key="oracle_performance_view")
    performance = view == "Performance & prediction log"
    st.markdown("#### Oracle crypto chart")
    dsn = configured_database()
    authorized = server_opt_in(AUTHORIZATION)
    feed = coinbase_feed() if authorized else None
    snapshot = feed.snapshot(asset) if feed else None
    now = utc_now()
    model, report, history, ledger_rows, failures = None, None, [], [], []
    problem = "Coinbase Exchange feed disabled. Server-side data-use authorization is required."
    if snapshot:
        st.caption(f"Coinbase Exchange · {product} · completed 1-minute USD candles · UTC")
        if snapshot.observed is not None:
            st.caption(f"Last successful refresh · {snapshot.observed:%Y-%m-%d %H:%M:%S} UTC")
        if snapshot.error:
            st.warning(f"Feed interrupted ({snapshot.error}). Next retry eligible at "
                       f"{snapshot.retry_at:%H:%M:%S} UTC.")
        problem = "Waiting for fresh completed candles."
    if dsn:
        try:
            log = prediction_log(dsn)
            if snapshot is not None:
                start_collector(dsn, log, feed)
                analysis = None, None, problem
                if snapshot.fresh(now) and not snapshot.error:
                    analysis = analyze_snapshot(snapshot.candles)
                _, report, _ = analysis
                model, problem = publish_snapshot(dsn, asset, snapshot.observed, snapshot.retry_at,
                                                  log, snapshot, analysis)
            if performance:
                ledger_rows, failures = ledger_history(dsn, asset, True, log)
                history = [row for row in ledger_rows if row["issued_at"] >= now - HISTORY]
            else:
                history, _ = ledger_history(dsn, asset, False, log)
        except (psycopg.Error, OSError):
            model, problem = None, "Oracle PostgreSQL ledger is unavailable. Issuance is paused."
    else:
        problem = "Configure the Oracle PostgreSQL ledger to issue and track live forecasts."
        if snapshot is not None and snapshot.fresh(now) and not snapshot.error:
            _, report, _ = analyze_snapshot(snapshot.candles)

    if snapshot is not None and not snapshot.candles.empty:
        frame = performance_frame(history)
        markers = frame.to_dict("records")
        st.iframe(chart_html(snapshot.candles, model, markers, limit=2880 if performance else 180,
                            asset=asset), height=400, alt=f"{product} candlestick chart and Oracle forecasts")
        st.caption(f"Latest displayed close · {snapshot.candles.index[-1] + MINUTE:%Y-%m-%d %H:%M} UTC")
    a, b = st.columns(2)
    a.metric("Reference UP probability", f"{model['p_up']:.1%}" if model else "—")
    b.metric("Reference NOT UP probability", f"{1-model['p_up']:.1%}" if model else "—")
    if model:
        st.metric("Forecast target price", f"${model['predicted_usd']:,.6g}")
        st.caption(f"Reference ${model['reference']:,.6g} · target {model['target']} · {model['version']}")
    else:
        st.info(problem)
    if performance:
        st.caption("TradingView marks available historical candles by outcome. "
                   "Scroll back for earlier candles in the two-day feed window.")
        render_performance(performance_frame(ledger_rows), failures, asset, now)
    else:
        backtest(report, product)
