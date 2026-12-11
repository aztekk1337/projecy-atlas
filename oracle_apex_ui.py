"""Compact, read-only summary of Apex evidence and forecast participation."""

from market_dashboard import setting

import pandas as pd
import streamlit as st

from oracle_apex import collect


def apex_panel(terms, estimate, quote, now, reversal):
    if str(setting("ATLAS_APEX_PANEL", "true")).lower() != "true":
        return
    try:
        result = collect(terms, estimate, quote, now, reversal)
    except (ArithmeticError, KeyError, TypeError, ValueError):
        return
    with st.expander("Apex · Unified Oracle Intelligence"):
        p = result["independent_yes"]
        if p is None:
            st.write("Insufficient evidence for a settlement probability.")
        else:
            st.write(f"**Oracle YES {p:.1%} · NO {1 - p:.1%}**")
            st.caption("Contribution · Existing independent Gaussian model")
        if result["market_midpoint"] is not None:
            st.caption(f"Kalshi YES midpoint {result['market_midpoint']:.1%} · Market benchmark")
        entries = result["layers"]
        rows = [{"Layer": name, "Data": row["quality"], "Source": row["source"] or "—",
                 "Age (s)": round(row["age_seconds"], 2) if row["age_seconds"] is not None else None,
                 "Contribution": "Live probability" if name in result["contributors"] else "—",
                 "Finding": row["implication"] or row["observations"].get("reason", "")}
                for name, row in entries.items()]
        st.dataframe(pd.DataFrame(rows), hide_index=True)
        if entries["Reversal"]["quality"] == "Observed":
            st.caption(f"Reversal Radar · {entries['Reversal']['observations']['state']}")
        if entries["Sentinel"]["observations"].get("model_disagreement") is not None:
            spread = entries["Sentinel"]["observations"]["model_disagreement"]
            st.caption(f"Independent model spread {spread * 100:.2f} percentage points")
        st.caption("What Oracle learned · View matched holdout scores in Test Lab. Apex challengers have no live weight.")
