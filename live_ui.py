"""Shared read-only data displays."""
from datetime import datetime, timezone
import os
import streamlit as st
import plotly.graph_objects as go
from live_data import intraday, kalshi_markets, timestamp, SERIES

@st.cache_data(ttl=60,show_spinner=False,max_entries=64)
def snapshot(symbol):
    return intraday(symbol)

@st.cache_data(ttl=15,show_spinner=False,max_entries=8)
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

def kalshi_authorized():
    # Server-side opt-in only. Do not expose an authorization switch to visitors.
    env=os.environ.get("ATLAS_KALSHI_AUTHORIZED")
    if env is not None:
        return env.strip().lower()=="true"
    try:
        value=st.secrets.get("ATLAS_KALSHI_AUTHORIZED",False)
        return value is True or (isinstance(value,str) and value.strip().lower()=="true")
    except Exception:
        return False

def quantity(value):
    return "—" if value is None else f"{value:,.2f}".rstrip("0").rstrip(".")

@st.fragment(run_every="5s")
def oracle_live(asset,horizon):
    st.markdown("#### Kalshi contract radar")
    if horizon!="15 minutes":
        st.caption("Contract discovery currently covers 15-minute series only.")
    elif not kalshi_authorized():
        st.info("KALSHI / DISABLED — server-side authorization required.")
        with st.expander("Enable the Kalshi feed"):
            st.write("After confirming permitted data use and private access or obtaining redistribution authorization, open Streamlit app settings > Secrets, add the setting below and reboot. This does not grant permission from Kalshi.")
            st.code('ATLAS_KALSHI_AUTHORIZED = "true"',language="toml")
            st.markdown("[Developer agreement](https://kalshi.com/developer-agreement) · [Market data documentation](https://docs.kalshi.com/getting_started/quick_start_market_data)")
    else:
        rows,error=market_snapshot(asset)
        now=datetime.now(timezone.utc)
        rows=[r for r in rows if timestamp(r["close"]) and timestamp(r["close"])>now]
        st.caption("Source: Kalshi REST market data · "+SERIES[asset]+" · snapshots ~15s / display ~5s")
        if error:
            st.warning("KALSHI / FEED ISSUE — "+error)
        elif not rows:
            st.info("KALSHI / NO OPEN CONTRACT — checking again automatically.")
        else:
            r=rows[0]
            st.success("KALSHI / SNAPSHOT RECEIVED")
            st.write(r["title"])
            st.caption(r["ticker"]+" · received UTC: "+r["observed"])
            remaining=max(0,int((timestamp(r["close"])-now).total_seconds()))
            a,b=st.columns(2)
            a.metric("YES ask",cents(r["yes_ask"]))
            b.metric("NO ask",cents(r["no_ask"]))
            a,b=st.columns(2)
            a.metric("YES bid",cents(r["yes_bid"]))
            b.metric("NO bid",cents(r["no_bid"]))
            a,b=st.columns(2)
            a.metric("Last YES trade",cents(r["last"]))
            b.metric("Closes in",f"{remaining//60}:{remaining%60:02d}")
            st.caption("Closes UTC: "+r["close"])
            a,b=st.columns(2)
            a.metric("YES market midpoint","—" if r["mid"] is None else f"{r['mid']*100:.1f}%")
            b.metric("NO market midpoint","—" if r["mid"] is None else f"{(1-r['mid'])*100:.1f}%")
            if r["mid"] is not None:
                st.progress(r["mid"])
            st.caption("Midpoints are quote-derived proxies, not Oracle predictions. REST quotes can lag and are not guaranteed fills.")
            a,b=st.columns(2)
            a.metric("Contract volume",quantity(r["volume"]))
            b.metric("Open interest",quantity(r["open_interest"]))
            with st.expander("Contract details and rules",expanded=False):
                st.write("Opened UTC: "+r["open"])
                if r["yes_label"]:
                    st.write("YES: "+r["yes_label"])
                if r["no_label"]:
                    st.write("NO: "+r["no_label"])
                if r["floor_strike"] is not None:
                    st.write(f"Reported floor strike: ${r['floor_strike']:,.6g} · {r['strike_type']}")
                    st.caption("Read the contract terms before interpreting this field as the price to beat.")
                st.write("YES bid / ask sizes: "+quantity(r["yes_bid_size"])+" / "+quantity(r["yes_ask_size"]))
                if r["rules"]:
                    st.text(r["rules"])
                if r["secondary_rules"]:
                    st.text(r["secondary_rules"])
            st.caption("Closing time is not necessarily settlement time.")
    st.markdown("[Official Kalshi markets](https://kalshi.com/markets)")
    st.markdown("#### Crypto reference chart")
    show_reference(asset+"-USD")
    st.caption("This chart is separate from the official settlement index. [Kalshi crypto settlement methodology](https://help.kalshi.com/en/articles/13823838-crypto-markets).")
