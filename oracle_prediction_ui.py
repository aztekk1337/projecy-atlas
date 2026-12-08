"""Oracle's synchronized chart, live performance ledger and separate backtest."""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Thread

import psycopg
import streamlit as st

from live_ui import server_opt_in
from oracle_backtest import analyze
from market_dashboard import contract_quote, exchange_quote, render_quotes
from oracle_terminal import live_chart
from oracle_collector import AUTHORIZATION, collect, run_forever, utc_now
from oracle_feed import ASSETS, CandleFeed, HISTORY, MINUTE
from oracle_storage import open_ledger, settings
from oracle_performance import performance_frame, render_performance


@st.cache_resource
def coinbase_feed():
    return CandleFeed()


@st.cache_data(max_entries=16, show_spinner=False)
def analyze_snapshot(candles):
    return analyze(candles, candles.index[-1] + MINUTE)


@st.cache_resource
def prediction_log(config):
    return open_ledger(config, initialize=not server_opt_in("ATLAS_ORACLE_MANAGED_SCHEMA"))


@st.cache_resource
def start_sampler(_feed):
    def sample():
        with ThreadPoolExecutor(max_workers=len(ASSETS)) as pool:
            while not stop.wait(1):
                list(pool.map(_feed.snapshot, ASSETS))

    stop = Event()
    Thread(target=sample, daemon=True, name="oracle-candle-sampler").start()
    return stop


@st.cache_resource
def start_collector(dsn, _log, _feed):
    worker = Thread(target=run_forever, args=(_log, _feed), daemon=True,
                    name="oracle-collector")
    worker.start()
    return worker


def configured_storage():
    def get(name):
        value = os.environ.get(name)
        if value is None:
            try:
                value = st.secrets.get(name)
            except (FileNotFoundError, KeyError):
                return None
        return value if isinstance(value, str) else None

    return settings(get)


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

    dsn = configured_storage()
    authorized = server_opt_in(AUTHORIZATION)
    feed = coinbase_feed() if authorized else None
    if feed is not None:
        start_sampler(feed)
    snapshot = feed.latest(asset) if feed is not None else None
    now = utc_now()
    model, report, history, ledger_rows, failures = None, None, [], [], []
    problem = ("Waiting for completed exchange candles." if authorized else
               "Coinbase market data is disabled.")
    if dsn:
        try:
            log = prediction_log(dsn)
            if snapshot is not None:
                if not server_opt_in("ATLAS_ORACLE_EXTERNAL_COLLECTOR"):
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
        except (psycopg.Error, OSError, ValueError):
            model, problem = None, "Oracle prediction ledger is unavailable. Issuance is paused."
    elif snapshot is not None:
        if snapshot.fresh(now) and not snapshot.error:
            candidate, report, problem = analyze_snapshot(snapshot.candles)
            if candidate is not None and snapshot.fresh(utc_now()):
                model = dict(candidate, recorded=False)
            elif candidate is not None:
                problem = "Waiting for fresh completed exchange candles."
        else:
            problem = "Waiting for fresh completed exchange candles."

    exchange = exchange_quote(asset)
    kalshi = contract_quote(asset)
    render_quotes(asset, model, exchange, kalshi, problem)
    if snapshot is not None and not snapshot.candles.empty:
        frame = performance_frame(history)
        live_chart(asset, snapshot.candles, model, frame.to_dict("records"),
                   2880 if performance else 180, exchange)
        with st.expander("Market data status"):
            st.caption(f"Last closed exchange candle · {snapshot.candles.index[-1] + MINUTE:%H:%M:%S} UTC")
            if snapshot.error:
                st.warning(f"Closed candles delayed · {snapshot.error}")
            st.caption(f"Coinbase order book · {exchange.get('book_status', 'Unavailable')}")
            if exchange.get("bid") is not None or exchange.get("ask") is not None:
                st.write(f"Best bid {exchange.get('bid')} · best ask {exchange.get('ask')}")
    if performance and not dsn:
        st.info("Prediction history and live performance reports are paused until a prediction ledger is configured.")
        backtest(report, product)
    elif performance:
        st.caption("TradingView marks available historical candles by outcome. "
                   "Scroll back for earlier candles in the two-day feed window.")
        render_performance(performance_frame(ledger_rows), failures, asset, now)
    else:
        backtest(report, product)
