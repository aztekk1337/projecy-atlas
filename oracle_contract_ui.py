"""Kalshi-specific display, with a single clock and no Coinbase proxy."""

import pandas as pd
import streamlit as st

from live_data import kalshi_markets, timestamp
from live_ui import server_opt_in
from market_dashboard import configured_kalshi, contract_quote, countdown, setting
from oracle_contract_data import INDICES, official_terms
from oracle_contract_model import features, train
from oracle_contract_service import ContractArchive, archive_path, publishable
from oracle_jsonl import utc_now
from oracle_terminal import benchmark_chart


@st.cache_data(ttl=10, max_entries=8, show_spinner=False)
def metadata(asset):
    markets, _ = kalshi_markets(asset)
    return markets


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
    stream, diagnostic = reference_connection_status()
    if terms:
        if stream:
            ticks = stream.reference_ticks(terms.index, utc_now())
            if not ticks:
                rows = stream.reference_diagnostics(terms.index, utc_now())
                diagnostic = rows[0]["Status"] if rows else "CF subscription unavailable"
        problem = f"Official CF Benchmarks · {diagnostic}"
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
        if server_opt_in("ATLAS_QUANT_SHADOW_AUTHORIZED"):
            with st.expander("Official-index mathematical research"):
                from oracle_quant_adapter import shadow_forecast
                simulate = st.checkbox("Include official-index Student-t simulation", key="oracle_cf_simulate")
                research = shadow_forecast(terms, ticks, utc_now(), simulate=simulate)
                if research["status"] == "research_only_unvalidated":
                    st.caption(f"Unvalidated Gaussian YES {research['probability_yes']:.1%} · "
                               f"{60 - research['remaining']}/60 observations · "
                               f"required remaining average {research['required_average']:.{terms.precision}f}")
                    if research["simulation"]:
                        st.caption(f"Unvalidated Student-t YES {research['simulation']['probability_yes']:.1%}")
                else:
                    st.caption(research["reason"])
    elif terms:
        render_coinbase_experiment(asset, terms)
    with st.expander("CF Benchmarks subscription diagnostics"):
        show_reference_diagnostics(asset)
    with st.expander("Official settlement rules and validation"):
        st.write(market.get("rules") or "Rules unavailable.")
        st.write(market.get("secondary_rules") or "")
        if model:
            st.dataframe(pd.DataFrame.from_dict(model.scores, orient="index"))
        if archive:
            st.dataframe(pd.DataFrame(archive.performance(asset)))


def reference_connection_status():
    if not server_opt_in("ATLAS_KALSHI_AUTHORIZED"):
        return None, "Kalshi market data authorization is disabled"
    if not setting("ATLAS_KALSHI_KEY_ID") or not setting("ATLAS_KALSHI_PRIVATE_KEY"):
        return None, "Kalshi signing configuration is missing"
    if not server_opt_in("ATLAS_CFBENCHMARKS_AUTHORIZED"):
        return None, "CF Benchmarks authorization is disabled in server configuration"
    try:
        return configured_kalshi(), "Waiting for official index ticks"
    except (ValueError, TypeError):
        return None, "Kalshi signing configuration is invalid"


def show_reference_diagnostics(asset):
    connection, status = reference_connection_status()
    if connection:
        st.dataframe(pd.DataFrame(connection.reference_diagnostics(INDICES[asset], utc_now())), hide_index=True)
        st.caption("The 1 Hz channel carries official settlement-window fields. The optional 5 Hz channel is measured separately.")
    else:
        st.caption(status)


def render_coinbase_experiment(asset, terms):
    if not (server_opt_in("ATLAS_COINBASE_CONTRACT_RESEARCH") and server_opt_in("ATLAS_COINBASE_AUTHORIZED")):
        return
    from oracle_coinbase_proxy import proxy_forecast
    from oracle_prediction_ui import coinbase_feed, start_sampler

    with st.expander("Experimental Coinbase proxy"):
        st.warning("Coinbase USD research estimate. Official Kalshi settlement uses CF Benchmarks.")
        feed = coinbase_feed()
        start_sampler(feed)
        simulate = st.checkbox("Include Student-t simulation", key="oracle_proxy_simulate")
        proxy = proxy_forecast(terms, feed.latest(asset), utc_now(), simulate=simulate)
        if proxy is None:
            st.caption("No eligible Coinbase observation. This research mode abstains during the final settlement minute.")
            return
        st.metric("Experimental Gaussian YES", f"{proxy['probability_yes']:.1%}")
        st.caption(f"Coinbase close {proxy['coinbase_close']:,.4f} USD · {proxy['coinbase_observed_at']} · "
                   f"conditional 90% model interval {proxy['lower']:,.4f}–{proxy['upper']:,.4f}")
        if simulate:
            st.metric("Experimental Student-t YES", f"{proxy['simulation']['probability_yes']:.1%}")
