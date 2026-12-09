"""Kalshi-specific display, with a single clock and no Coinbase proxy."""

import pandas as pd
import streamlit as st

from live_data import kalshi_markets, timestamp
from live_ui import server_opt_in
from market_dashboard import contract_quote, countdown, setting
from oracle_contract_data import BenchmarkStream, official_terms
from oracle_contract_model import features, train
from oracle_contract_service import ContractArchive, archive_path, publishable
from oracle_jsonl import utc_now
from oracle_terminal import benchmark_chart


@st.cache_data(ttl=10, max_entries=8, show_spinner=False)
def metadata(asset):
    markets, _ = kalshi_markets(asset)
    return markets


@st.cache_resource
def benchmark_connection(key, pem):
    return BenchmarkStream(key, pem).start()


@st.cache_resource
def contract_archive(path):
    return ContractArchive(path)


@st.cache_data(ttl=60, max_entries=16, show_spinner=False)
def contract_model(path, asset, _archive):
    return train(_archive.samples.values(), _archive.settled(), asset)


@st.fragment(run_every="1s")
def contract_panel(asset):
    now = utc_now()
    quote = contract_quote(asset)
    market = quote.get("contract")
    if not market and server_opt_in("ATLAS_KALSHI_AUTHORIZED"):
        market = next((row for row in metadata(asset)
                       if timestamp(row["open"]) <= now < timestamp(row["close"])), None)
        if market:
            quote = {**market, "status": "REST snapshot"}
    st.markdown("#### Kalshi contract forecast")
    if not market or not timestamp(market.get("close")) or now >= timestamp(market["close"]):
        st.info("Active contract unavailable. Waiting for synchronized Kalshi metadata.")
        if quote.get("error"):
            st.caption(quote["error"])
        return
    st.write(market["ticker"])
    st.caption(f"Opens {market['open']} · closes {market['close']}")
    a, b, c = st.columns(3)
    a.metric("Contract countdown", countdown(market["close"], now.timestamp()))
    terms = official_terms(asset, market)
    b.metric("Official price to beat", f"${terms.target:,.{terms.precision}f}" if terms else "Unavailable")
    ticks, model, estimate, identity, archive = [], None, None, None, None
    problem = "Contract terms or settlement methodology unavailable."
    if terms and server_opt_in("ATLAS_CFBENCHMARKS_AUTHORIZED"):
        key, pem = setting("ATLAS_KALSHI_KEY_ID"), setting("ATLAS_KALSHI_PRIVATE_KEY")
        if key and pem:
            try:
                ticks = benchmark_connection(key, pem).view(terms.index, now)
            except (ValueError, TypeError):
                ticks = []
        problem = "Authorized CF Benchmarks index is unavailable."
    elif terms:
        problem = "Authorized CF Benchmarks index is required."
    if ticks:
        index = ticks[-1]["price"]
        c.metric("CF index − target", f"{index - float(terms.target):+,.6g} USD")
        st.caption(f"CF Benchmarks {terms.index} · ${index:,.{terms.precision}f} · settlement uses the rounded final-minute average")
        root = archive_path(setting)
        if root:
            try:
                archive = contract_archive(root)
                model = contract_model(root, asset, archive)
                writer = None if server_opt_in("ATLAS_ORACLE_EXTERNAL_COLLECTOR") else archive
                estimate, identity = publishable(writer, terms, ticks, quote, now, model)
                problem = ("Waiting for validated historical settlement coverage for this horizon."
                           if model is None or features(terms, ticks, quote.get("volume_observation"), now)
                           is not None else "Current authorized index or volume inputs are incomplete.")
            except (OSError, ValueError):
                problem = "Contract forecast storage or model is unavailable."
        else:
            problem = "Configure shared persistent contract storage to train and record forecasts."
    else:
        c.metric("CF index − target", "Unavailable")
    a, b = st.columns(2)
    a.metric("Oracle contract YES", f"{estimate:.1%}" if estimate is not None else "Unavailable")
    b.metric("Oracle contract NO", f"{1 - estimate:.1%}" if estimate is not None else "Unavailable")
    bid, ask = quote.get("yes_bid"), quote.get("yes_ask")
    no_bid, no_ask = quote.get("no_bid"), quote.get("no_ask")
    def cents(value):
        return "—" if value is None else f"{100 * value:.1f}¢"
    st.caption(f"Kalshi {quote['status']} · YES {cents(bid)} bid / {cents(ask)} ask · "
               f"NO {cents(no_bid)} bid / {cents(no_ask)} ask")
    if estimate is None:
        st.info(problem)
    else:
        st.caption(f"{model.version} · {('Recorded checkpoint ' + identity) if identity else 'Live estimate between recorded checkpoints'}")
        if quote["status"] == "Live" and bid is not None and ask is not None and 0 <= bid <= ask <= 1:
            midpoint = (bid + ask) / 2
            spread = estimate - midpoint
            st.write(f"Oracle YES − Kalshi YES midpoint {spread:+.1%}")
            if abs(spread) >= .15:
                st.warning("Large discrepancy. Investigate timing, liquidity, and model calibration.")
    if ticks:
        benchmark_chart(terms, ticks)
    with st.expander("Official settlement rules and validation"):
        st.write(market.get("rules") or "Rules unavailable.")
        st.write(market.get("secondary_rules") or "")
        if model:
            st.dataframe(pd.DataFrame.from_dict(model.scores, orient="index"))
        if archive:
            st.dataframe(pd.DataFrame(archive.performance(asset)))
