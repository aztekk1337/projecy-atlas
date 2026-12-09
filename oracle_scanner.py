"""Read-only overview of supported active Kalshi quarter-hour contracts."""

import pandas as pd
import streamlit as st

from live_ui import server_opt_in
from market_dashboard import configured_kalshi, contract_quote
from oracle_contract_data import official_terms
from oracle_contract_ui import metadata
from oracle_feed import ASSETS
from oracle_jsonl import utc_now
from oracle_quant_adapter import live_forecast, settlement_call


@st.fragment(run_every="1s")
def scanner_panel():
    st.header("Kalshi 15-minute market scanner")
    rows = []
    now = utc_now()
    try:
        stream = configured_kalshi()
    except (ValueError, TypeError):
        stream = None
    for asset in ASSETS:
        quote = contract_quote(asset)
        market = quote.get("contract")
        terms = official_terms(asset, market)
        if terms is None and server_opt_in("ATLAS_KALSHI_AUTHORIZED"):
            terms = next((item for row in metadata(asset) if (item := official_terms(asset, row))
                          and item.opened <= now < item.closes), None)
        ticks = stream.reference_ticks(terms.index, now) if stream and terms else []
        model = live_forecast(terms, ticks, now, simulate=False)
        p = model.get("probability_yes")
        rows.append({"Asset": asset, "Oracle call": settlement_call(p), "Contract": terms.ticker if terms else "Unavailable",
                     "Closes UTC": terms.closes.strftime("%H:%M:%S") if terms else "—",
                     "Target": str(terms.target) if terms else "—",
                     "Experimental YES": p, "Experimental NO": 1 - p if p is not None else None,
                     "Quote feed": quote.get("status", "Unavailable"),
                     "Reference": "Fresh · model ready" if p is not None else model["reason"]})
    st.dataframe(pd.DataFrame(rows), hide_index=True, column_config={
        "Experimental YES": st.column_config.NumberColumn(format="percent"),
        "Experimental NO": st.column_config.NumberColumn(format="percent")})
    st.caption("Contract metadata can be available without a current authenticated quote. Estimates are research.")
