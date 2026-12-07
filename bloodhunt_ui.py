"""BLOODHUNT dashboard; separate local and scheduled paper accounts."""
import json
from urllib.request import urlopen
import pandas as pd
import streamlit as st
import plotly.graph_objects as go
from bloodhunt_data import discovery,dex_quote
from bloodhunt_engine import fresh,step,screen,estimated_equity

@st.cache_data(ttl=180,show_spinner=False)
def feed():
    return discovery()

@st.cache_data(ttl=60,show_spinner=False)
def remote():
    try:
        with urlopen("https://raw.githubusercontent.com/aztekk1337/projecy-atlas/bloodhunt-state/bloodhunt.json",timeout=5) as r:
            return json.loads(r.read(2_000_000))
    except Exception:
        return None

def metrics(state,prefix):
    a,b,c=st.columns(3)
    a.metric(prefix+" cash",f"${state['cash']:.2f}")
    b.metric("Estimated net equity",f"${estimated_equity(state):.2f}")
    c.metric("Positions",len(state["positions"]))
    st.caption("Equity uses last observed quotes, which may be stale; illiquid assets may be unsellable.")
    if state["positions"]:
        st.dataframe(pd.DataFrame(state["positions"].values()),hide_index=True)
    if state["history"]:
        st.dataframe(pd.DataFrame(state["history"][-100:]),hide_index=True)
    if state["last_scan"]:
        st.caption("Last scan: "+state["last_scan"])
        st.write(state["decisions"])

def scanner():
    st.markdown("### 🦇 BLOODHUNT / DEX RADAR")
    st.caption("New and trending pools • Solana / Ethereum / Base • not exclusively meme coins")
    st.warning("SIMULATION ONLY. Liquidity/activity screens are not contract audits or rug-pull detection. No wallet, no blockchain trades.")
    if "bloodhunt" not in st.session_state:
        st.session_state.bloodhunt=fresh()
    st.caption("Independent $50 virtual account · $5 entry · two positions maximum · 0.5% fee and 2% slippage per side (assumed).")
    @st.fragment(run_every="180s")
    def panel():
        state=st.session_state.bloodhunt
        auto=st.toggle("BLOODHUNT auto paper scan",key="bloodhunt_auto",value=False)
        manual=st.button("Scan pools now",key="bloodhunt_scan")
        if manual or auto:
            with st.spinner("Scanning public DEX feeds…"):
                pools,errors=feed()
                st.session_state.bloodhunt_pools=pools
                st.session_state.bloodhunt_errors=errors
                if auto and (pools or state["positions"]):
                    step(state,pools,dex_quote)
        st.caption("When enabled, scans approximately every 3 minutes while connected. Turn off to pause simulated orders. Manual scan is research only.")
        for error in st.session_state.get("bloodhunt_errors",[]):
            st.warning("Feed issue: "+error)
        pools=st.session_state.get("bloodhunt_pools",[])
        if pools:
            rows=[{**p,"screen":screen(p)} for p in pools]
            df=pd.DataFrame(rows)
            st.dataframe(df[["name","network","price","liquidity","volume","momentum","age_minutes","screen","address"]],hide_index=True)
            valid=df.dropna(subset=["liquidity","momentum"])
            if not valid.empty:
                fig=go.Figure(go.Scatter(x=valid.liquidity,y=valid.momentum,mode="markers",text=valid.name,marker=dict(color=["#ff4260" if x=="Candidate" else "#74414c" for x in valid.screen],size=10)))
                fig.update_layout(template="plotly_dark",paper_bgcolor="#100910",plot_bgcolor="#100910",height=300,xaxis_title="Pool liquidity (USD)",yaxis_title="1h price change (%)",margin=dict(l=8,r=8,t=10,b=10))
                st.plotly_chart(fig,use_container_width=True,config={"displaylogo":False})
        else:
            st.info("No pools loaded yet. Use Scan pools now.")
        metrics(state,"Session")
        st.download_button("Export BLOODHUNT session",json.dumps(state,indent=2),"bloodhunt_session.json","application/json")
    panel()
    st.subheader("Autonomous BLOODHUNT")
    st.caption("Separate public simulated account. GitHub runs every 15 minutes when available; pausing the session does not pause this workflow.")
    state=remote()
    if state:
        metrics(state,"Scheduled")
        if state.get("feed_errors"):
            st.warning(str(state["feed_errors"]))
        if state.get("candidates"):
            st.dataframe(pd.DataFrame(state["candidates"])[["name","network","liquidity","volume","momentum","screen"]],hide_index=True)
    else:
        st.info("Scheduled ledger not available yet.")
    st.markdown("[Open or pause BLOODHUNT workflow](https://github.com/aztekk1337/projecy-atlas/actions/workflows/bloodhunt.yml)")
