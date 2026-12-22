"""Read-only overview of supported active Kalshi quarter-hour contracts."""

import pandas as pd
import streamlit as st

from live_data import kalshi_markets
from live_ui import server_opt_in
from market_dashboard import configured_kalshi, contract_quote
from oracle_contract_data import official_terms
from oracle_contract_ui import metadata
from oracle_feed import ASSETS
from oracle_jsonl import utc_now
from oracle_public_guide import public_research
from oracle_quant_adapter import live_forecast, settlement_call


def _terms(asset, now):
    quote = contract_quote(asset)
    market = quote.get("contract")
    terms = official_terms(asset, market)
    if terms is None and server_opt_in("ATLAS_KALSHI_AUTHORIZED"):
        terms = next((item for row in metadata(asset) if (item := official_terms(asset, row))
                      and item.opened <= now < item.closes), None)
    if terms is None:
        markets, _error = kalshi_markets(asset)
        if markets:
            terms = official_terms(asset, markets[0])
    return terms, quote


@st.fragment(run_every="1s")
def scanner_panel():
    st.header("Kalshi 15-minute market scanner")
    st.caption("A Coinbase guide is only a read. Kalshi settles on CF Benchmarks, and Atlas does not place the order.")
    rows = []
    now = utc_now()
    try:
        stream = configured_kalshi()
    except (ValueError, TypeError):
        stream = None
    for asset in ASSETS:
        terms, quote = _terms(asset, now)
        ticks = stream.reference_ticks(terms.index, now) if stream and terms else []
        model = live_forecast(terms, ticks, now, simulate=False)
        guide = public_research(asset, terms, now) if model.get("probability_yes") is None and terms else None
        probability = guide["probability_yes"] if guide else model.get("probability_yes")
        if guide:
            source, note = "Coinbase guide", guide["reason"]
        elif probability is not None:
            source, note = "CF Benchmarks", "Fresh · model ready"
        else:
            source, note = "Waiting", model.get("reason")
        rows.append({"Asset": asset, "Call": settlement_call(probability), "Source": source,
                     "Contract": terms.ticker if terms else "Unavailable",
                     "Closes UTC": terms.closes.strftime("%H:%M:%S") if terms else "—",
                     "Target": str(terms.target) if terms else "—",
                     "YES": probability, "NO": 1 - probability if probability is not None else None,
                     "Quote feed": quote.get("status", "Unavailable"), "Note": note})
    st.dataframe(pd.DataFrame(rows), hide_index=True, column_config={
        "YES": st.column_config.NumberColumn(format="percent"),
        "NO": st.column_config.NumberColumn(format="percent")})
    st.caption("Contract metadata can be available without a current authenticated quote. Estimates are research.")
