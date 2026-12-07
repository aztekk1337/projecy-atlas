"""Shared read-only data displays."""
from datetime import datetime, timezone
import os
import streamlit as st
import plotly.graph_objects as go
from live_data import intraday, kalshi_markets, timestamp

@st.cache_data(ttl=60,show_spinner=False,max_entries=64)
def snapshot(symbol):
    return intraday(symbol)

@st.cache_data(ttl=30,show_spinner=False,max_entries=8)
def market_snapshot(asset):
    return kalshi_markets(asset)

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

def cents(value):
    return "—" if value is None else f"{value*100:.1f}¢"

@st.fragment(run_every="10s")
def oracle_live(asset,horizon):
    show_reference(asset+"-USD")
    st.markdown("#### Kalshi contract radar")
    if horizon!="15 minutes":
        st.caption("Contract discovery currently covers 15-minute series only.")
        return
    if os.environ.get("ATLAS_KALSHI_AUTHORIZED","").lower()!="true":
        st.info("Kalshi feed disabled by operator. Confirm permitted data use and private access or redistribution authorization before enabling.")
        st.markdown("[Official Kalshi markets](https://kalshi.com/markets) · [API documentation](https://docs.kalshi.com/getting_started/quick_start_market_data)")
        return
    rows,error=market_snapshot(asset)
    now=datetime.now(timezone.utc)
    rows=[r for r in rows if timestamp(r["close"]) and timestamp(r["close"])>now]
    if error:
        st.warning(error)
    if not rows:
        st.info("No currently open 15-minute contract returned. Retrying automatically.")
        return
    r=rows[0]
    st.write(r["title"])
    st.caption(r["ticker"]+" · Kalshi snapshot UTC: "+r["observed"])
    remaining=max(0,int((timestamp(r["close"])-now).total_seconds()))
    a,b=st.columns(2)
    a.metric("YES bid / ask",cents(r["yes_bid"])+" / "+cents(r["yes_ask"]))
    b.metric("NO bid / ask",cents(r["no_bid"])+" / "+cents(r["no_ask"]))
    a,b=st.columns(2)
    a.metric("YES market midpoint","—" if r["mid"] is None else f"{r['mid']*100:.1f}%")
    b.metric("Closes in",f"{remaining//60}:{remaining%60:02d}")
    st.caption("Market midpoint is not an Oracle forecast. Quote refresh ~30s; countdown ~10s. Close time may differ from settlement.")
    if r["rules"]:
        with st.expander("Contract resolution rules"):
            st.text(r["rules"])
