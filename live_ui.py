"""Shared read-only data displays."""
from datetime import datetime, timezone
import os
import streamlit as st
import plotly.graph_objects as go
from live_data import intraday, timestamp

@st.cache_data(ttl=60,show_spinner=False,max_entries=64)
def snapshot(symbol):
    return intraday(symbol)

def show_reference(symbol):
    item,error=snapshot(symbol)
    if not item:
        st.warning(error or "Intraday reference unavailable.")
        return
    observed=timestamp(item["at"])
    st.metric("Latest intraday USD reference",f"${item['price']:,.6g}")
    st.caption("Yahoo Finance · 1-minute bars (may be delayed) · Bar UTC: "+item["at"]+" · fetched: "+item["observed"])
    if not observed or (datetime.now(timezone.utc)-observed).total_seconds()>180:
        st.warning("Older reference / market may be closed or feed delayed.")
    series=item["chart"]
    fig=go.Figure(go.Scatter(x=series.index,y=series.values,mode="lines",line=dict(color="#dc4565",width=2)))
    fig.update_layout(template="plotly_dark",paper_bgcolor="#100912",plot_bgcolor="#100912",height=265,margin=dict(l=8,r=8,t=12,b=10),yaxis_title="USD",xaxis_title="Bar time",uirevision=symbol)
    st.plotly_chart(fig,use_container_width=True,config={"displaylogo":False,"scrollZoom":False,"responsive":True})
    st.caption("Display only. Not an executable quote or contract settlement index.")

def server_opt_in(key):
    # Server-side opt-in only. Do not expose an authorization switch to visitors.
    env=os.environ.get(key)
    if env is not None:
        return env.strip().lower()=="true"
    try:
        value=st.secrets.get(key,False)
        return value is True or (isinstance(value,str) and value.strip().lower()=="true")
    except Exception:
        return False
