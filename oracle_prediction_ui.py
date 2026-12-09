"""Oracle's synchronized chart, live performance ledger and separate backtest."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event, Thread

import psycopg
import streamlit as st

from live_ui import server_opt_in
from oracle_backtest import analyze
from market_dashboard import configured_kalshi, exchange_quote, render_quotes, setting
from oracle_terminal import live_chart
from oracle_collector import AUTHORIZATION, collect, run_forever, utc_now
from oracle_feed import ASSETS, CandleFeed, MINUTE
from oracle_storage import open_ledger, settings, storage_problem
from oracle_jsonl import utc
from oracle_performance import performance_frame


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
def start_collector(config, _log, _feed):
    from oracle_collector import start_services

    try:
        market = configured_kalshi()
    except (ValueError, TypeError):
        market = None
    start_services(_log, _feed, setting, market=market)
    worker = Thread(target=run_forever, args=(_log, _feed), daemon=True,
                    name="oracle-collector")
    worker.start()
    return worker


def configured_storage():
    return settings(setting)


def activate_recording():
    config = configured_storage()
    if not config:
        return "Recording requires ATLAS_ORACLE_DATA_DIR on a persistent writable volume."
    try:
        log = prediction_log(config)
        if not server_opt_in("ATLAS_ORACLE_EXTERNAL_COLLECTOR"):
            feed = coinbase_feed() if server_opt_in(AUTHORIZATION) else None
            start_collector(config, log, feed)
    except (psycopg.Error, OSError, ValueError) as exc:
        return storage_problem(exc)
    return None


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
def ledger_history(config, asset, _log):
    return _log.history(asset, utc_now() - 180 * MINUTE)


@st.cache_data(ttl=5, max_entries=24, show_spinner=False)
def publish_snapshot(dsn, asset, observed, retry_at, _log, _snapshot, _analysis):
    return collect(_log, asset, _snapshot, _analysis)


@st.fragment(run_every="1s")
def prediction_panel(asset):
    product = f"{asset}-USD"
    dsn = configured_storage()
    authorized = server_opt_in(AUTHORIZATION)
    feed = coinbase_feed() if authorized else None
    if feed is not None:
        start_sampler(feed)
    snapshot = feed.latest(asset) if feed is not None else None
    now = utc_now()
    model, report, history = None, None, []
    problem = ("Waiting for completed exchange candles." if authorized else
               "Coinbase market data is disabled.")
    if dsn:
        try:
            log = prediction_log(dsn)
            if snapshot is not None:
                analysis = None, None, problem
                if snapshot.fresh(now) and not snapshot.error:
                    analysis = analyze_snapshot(snapshot.candles)
                _, report, _ = analysis
                if not server_opt_in("ATLAS_ORACLE_EXTERNAL_COLLECTOR"):
                    model, problem = publish_snapshot(dsn, asset, snapshot.observed, snapshot.retry_at,
                                                      log, snapshot, analysis)
            history = ledger_history(dsn, asset, log)
            if server_opt_in("ATLAS_ORACLE_EXTERNAL_COLLECTOR") and authorized:
                active = [row for row in history if utc(row["issued_at"]) <= now < utc(row["target_at"])]
                if active and snapshot is not None and snapshot.fresh(now) and not snapshot.error:
                    saved = max(active, key=lambda row: row["issued_at"])
                    model = {"at": saved["issued_at"].isoformat(), "target": saved["target_at"].isoformat(),
                             "p_up": saved["probability_up"], "reference": saved["reference_usd"],
                             "predicted_usd": saved["predicted_usd"], "version": saved["model_version"]}
                else:
                    problem = "Waiting for the external collector to record a forecast from fresh candles."
        except (psycopg.Error, OSError, ValueError) as exc:
            model, problem = None, storage_problem(exc)
    elif snapshot is not None:
        if snapshot.fresh(now) and not snapshot.error:
            candidate, report, problem = analyze_snapshot(snapshot.candles)
            if candidate is not None and snapshot.fresh(utc_now()):
                model = dict(candidate, recorded=False)
                problem = "Preview only. Set ATLAS_ORACLE_DATA_DIR to record forecasts."
            elif candidate is not None:
                problem = "Waiting for fresh completed exchange candles."
        else:
            problem = "Waiting for fresh completed exchange candles."

    exchange = exchange_quote(asset)
    render_quotes(asset, model, exchange, problem)
    if snapshot is not None and not snapshot.candles.empty:
        frame = performance_frame(history)
        live_chart(asset, snapshot.candles, model, frame.to_dict("records"),
                   180, exchange)
        with st.expander("Market data status"):
            st.caption(f"Last closed exchange candle · {snapshot.candles.index[-1] + MINUTE:%H:%M:%S} UTC")
            if snapshot.error:
                st.warning(f"Closed candles delayed · {snapshot.error}")
            st.caption(f"Coinbase order book · {exchange.get('book_status', 'Unavailable')}")
            if exchange.get("bid") is not None or exchange.get("ask") is not None:
                st.write(f"Best bid {exchange.get('bid')} · best ask {exchange.get('ask')}")
    backtest(report, product)
