"""Oracle-only forecast and observation logging; no orders or settlement."""
from datetime import datetime, timezone
import pandas as pd
import streamlit as st
from live_ui import snapshot
from oracle_model import forecast, record, resolve, results

@st.fragment(run_every="10s")
def prediction_panel(asset,horizon):
    st.markdown("#### Oracle research model")
    if horizon!="15 minutes":
        st.info("The research model currently supports the 15-minute reference-price horizon only.")
        return
    st.caption("Model input: existing Yahoo Finance minute history, separate from the display-only TradingView chart. Forecast: whether the reference close 15 minutes after the last completed minute is strictly higher. Not a Kalshi YES/NO estimate or settlement index.")
    auto=st.toggle("Automatically record research predictions",value=False,key="oracle_record_auto")
    log=st.session_state.setdefault("oracle_prediction_log",[])
    now=datetime.now(timezone.utc)
    item,error=snapshot(asset+"-USD")
    if item and "history" in item:
        resolve(log,asset,item["history"],now)
        model,problem=forecast(item["history"],now)
    else:
        model,problem=None,error or "Historical reference unavailable."
    if model:
        a,b=st.columns(2)
        a.metric("Reference UP probability",f"{100*model['p_up']:.1f}%")
        b.metric("Reference NOT UP probability",f"{100*(1-model['p_up']):.1f}%")
        st.progress(model["p_up"])
        st.caption(f"Experimental {model['version']} · momentum regime: {model['regime']} · comparable windows: {model['similar']}")
        st.caption("Reference close UTC: "+model["at"]+" · forecast target UTC: "+model["target"])
        st.write(f"Starting reference: ${model['reference']:,.6g}")
        with st.expander("Historical validation",expanded=True):
            a,b=st.columns(2)
            a.metric("Holdout accuracy",f"{model['accuracy']:.1%}")
            b.metric("Holdout Brier score",f"{model['brier']:.3f}")
            st.caption(f"Earlier training windows: {model['training']} · later non-overlapping holdout: {model['holdout']} · historical base-rate Brier: {model['baseline_brier']:.3f}. Lower Brier is better.")
            if model["brier"]>=model["baseline_brier"]:
                st.warning("This model did not beat the historical base-rate benchmark on the holdout.")
            st.caption("Small rolling dataset, unvalidated across regimes. Historical reference outcomes are not official Kalshi results.")
        if auto and len(log)<1000:
            record(log,asset,model)
        if st.button("Record this research forecast",disabled=auto or len(log)>=1000,key="oracle_record_once"):
            if record(log,asset,model):
                st.success("Research forecast recorded.")
            else:
                st.info("A forecast for this asset already covers this interval.")
    else:
        a,b=st.columns(2)
        a.metric("Reference UP probability","—")
        b.metric("Reference NOT UP probability","—")
        st.warning(problem)
    st.markdown("#### Recorded research results")
    stats=results(log)
    a,b=st.columns(2)
    a.metric("Recorded forecasts",len(log))
    b.metric("Resolved references",stats["count"])
    a,b=st.columns(2)
    a.metric("Observed accuracy","—" if stats["accuracy"] is None else f"{stats['accuracy']:.1%}")
    b.metric("Observed Brier","—" if stats["brier"] is None else f"{stats['brier']:.3f}")
    if log:
        st.dataframe(pd.DataFrame(list(reversed(log[-100:]))),hide_index=True)
        st.download_button("Export prediction research CSV",pd.DataFrame(log).to_csv(index=False),"oracle_research.csv","text/csv")
    if len(log)>=1000:
        st.warning("Session log is full; export before starting a new session.")
    st.caption("Session-only observations; only selected asset is refreshed. Missing exact target bars are not invented. No simulated payout or real orders.")
