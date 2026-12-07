"""Live BLOODHUNT activity dashboard. Session and scheduled ledgers are separate."""
import json
import time
from datetime import datetime, timezone
from urllib.request import Request,urlopen
import pandas as pd
import streamlit as st
import plotly.graph_objects as go
from bloodhunt_data import discovery,dex_quote
from bloodhunt_engine import fresh,estimated_equity
from bloodhunt_telemetry import run_scan,position_rows

INTERVAL=180
WORKFLOW="https://github.com/aztekk1337/projecy-atlas/actions/workflows/bloodhunt.yml"

@st.cache_data(ttl=150,show_spinner=False)
def feed():
    return discovery()

@st.cache_data(ttl=25,show_spinner=False)
def remote():
    try:
        req=Request("https://raw.githubusercontent.com/aztekk1337/projecy-atlas/bloodhunt-state/bloodhunt.json",headers={"Cache-Control":"no-cache"})
        with urlopen(req,timeout=5) as r:
            return json.loads(r.read(2_000_000))
    except Exception:
        return None

def radar(active):
    # Decorative sweep only, never fabricated market activity.
    css="""<style>
    .bh-radar{width:106px;height:106px;border:1px solid #a82c48;border-radius:50%;position:relative;overflow:hidden;margin:8px auto;background:repeating-radial-gradient(circle,transparent 0 16px,#552032 17px 18px),linear-gradient(90deg,transparent 49%,#552032 50%,transparent 51%),linear-gradient(0deg,transparent 49%,#552032 50%,transparent 51%),#15080f;box-shadow:0 0 24px #a51b3533}
    .bh-sweep{position:absolute;inset:0;border-radius:50%;background:conic-gradient(from 0deg,transparent 0deg 295deg,#ed314d55 359deg,#ff657a 360deg);animation:bhspin 1.6s linear infinite}
    @keyframes bhspin{to{transform:rotate(360deg)}}
    @media(prefers-reduced-motion:reduce){.bh-sweep{animation:none}}
    </style>"""
    st.markdown(css+'<div class="bh-radar">'+('<div class="bh-sweep"></div>' if active else '')+'</div>',unsafe_allow_html=True)

def display_scan(state):
    t=state.get("telemetry")
    if not t:
        st.info("No recorded scan attempt yet." if not state.get("last_scan") else "Earlier scan recorded; detailed telemetry begins on the next attempt.")
        return
    st.caption("Latest scan outcome: "+t["status"]+" · "+t["at"])
    a,b,c=st.columns(3)
    a.metric("Pools found",t["discovered"])
    b.metric("Passed initial screen",t["qualified"])
    c.metric("Rejected",t["discovered"]-t["qualified"])
    st.caption(f"Recorded scan attempts: {state.get('scan_count',0)} · Paper orders this scan: {t['new_trades']}")
    if t.get("errors"):
        for err in t["errors"]:
            st.warning("Feed issue: "+err)
    if t["rejections"]:
        with st.expander("Why pools were rejected",expanded=True):
            st.dataframe(pd.DataFrame([{"Reason":k,"Pools":v} for k,v in t["rejections"].items()]),hide_index=True)
    with st.expander("Latest scan decisions",expanded=True):
        for decision in t["decisions"]:
            st.write(decision)
    st.caption("Passing the initial screen is not a buy signal guarantee or a contract safety audit.")

def metrics(state,prefix):
    a,b,c=st.columns(3)
    a.metric(prefix+" cash",f"${state['cash']:.2f}")
    b.metric("Last-mark equity",f"${estimated_equity(state):.2f}")
    c.metric("Open positions",len(state["positions"]))
    st.caption("Estimated equity and P&L use last observed quotes, not executable prices; illiquid assets may be unsellable.")
    if state["positions"]:
        st.dataframe(pd.DataFrame(position_rows(state)),hide_index=True,column_config={"Est. P&L ($)":st.column_config.NumberColumn(format="%.4f"),"Est. P&L (%)":st.column_config.NumberColumn(format="%.2f%%")})
    else:
        st.caption("No open positions.")
    st.markdown("**Paper trade feed — newest first**")
    if state["history"]:
        st.dataframe(pd.DataFrame(list(reversed(state["history"][-100:]))),hide_index=True)
    else:
        st.caption("No simulated trades yet.")

def pool_chart(pools):
    if not pools:
        return
    df=pd.DataFrame(pools)
    st.dataframe(df[["name","network","price","liquidity","volume","momentum","age_minutes","screen","address"]],hide_index=True)
    valid=df.dropna(subset=["liquidity","momentum"])
    if not valid.empty:
        fig=go.Figure(go.Scatter(x=valid.liquidity,y=valid.momentum,mode="markers",text=valid.name,marker=dict(color=["#ff4260" if x=="Candidate" else "#74414c" for x in valid.screen],size=10)))
        fig.update_layout(template="plotly_dark",paper_bgcolor="#100910",plot_bgcolor="#100910",height=300,xaxis_title="Pool liquidity (USD)",yaxis_title="1h price change (%)",margin=dict(l=8,r=8,t=10,b=10))
        st.plotly_chart(fig,use_container_width=True,config={"displaylogo":False,"scrollZoom":False,"responsive":True})

@st.fragment(run_every="5s")
def session_panel():
    state=st.session_state.bloodhunt
    auto=st.toggle("BLOODHUNT auto paper scan",key="bloodhunt_auto",value=False)
    now=time.monotonic()
    last=st.session_state.get("bloodhunt_attempt")
    remaining=max(0,INTERVAL-(now-last)) if last is not None else 0
    manual=st.button("Scan pools now (research)",key="bloodhunt_scan",disabled=auto or (last is not None and now-last<15))
    slot=st.empty()
    research=st.toggle("Auto-refresh research feed (no orders)",value=False,key="bloodhunt_research",disabled=auto)
    due=(auto or research) and remaining<=0
    if manual or due:
        with slot.container():
            st.markdown("**SCANNING — requesting DEX data**")
            radar(True)
        try:
            pools,errors=feed()
            with slot.container():
                st.markdown("**ANALYZING — screening pools and checking paper positions**")
                radar(True)
            run_scan(state,pools,errors,dex_quote,auto=auto)
        except Exception as exc:
            state["telemetry"]={"at":datetime.now(timezone.utc).isoformat(),"status":"SCAN ERROR","discovered":0,"qualified":0,"rejections":{},"decisions":["Scan interrupted; inspect logs"],"errors":[type(exc).__name__],"new_trades":0}
            state["scan_count"]=state.get("scan_count",0)+1
        finally:
            st.session_state.bloodhunt_attempt=time.monotonic()
            remaining=INTERVAL
            t=state.get("telemetry")
            if t:
                events=st.session_state.get("bloodhunt_scan_events",[])
                st.session_state.bloodhunt_scan_events=([dict(t)]+events)[:20]
    with slot.container():
        st.markdown("**AUTO ARMED — "+("HOLDING" if state["positions"] else "WAITING FOR NEXT SCAN")+"**" if auto else ("**RESEARCH MODE — no paper orders**" if research else "**IDLE — automatic paper orders paused**"))
        radar(False)
        if auto or research:
            seconds=int(remaining+.999)
            st.caption(f"Next {'paper' if auto else 'research'} scan in about {seconds//60}:{seconds%60:02d}")
            st.progress(min(1.0,max(0.0,1-remaining/INTERVAL)))
    st.caption("Activity refreshes every 5 seconds while connected; scans run about every 3 minutes. Research scans may reuse cached market data. Closing the terminal stops session scans.")
    display_scan(state)
    events=st.session_state.get("bloodhunt_scan_events",[])
    if events:
        with st.expander("Recent scanner activity"):
            st.dataframe(pd.DataFrame([{"UTC":e["at"],"Outcome":e["status"],"Pools":e["discovered"],"Qualified":e["qualified"],"Paper orders":e["new_trades"]} for e in events]),hide_index=True)
    metrics(state,"Session")
    pool_chart(state.get("candidates",[]))
    st.download_button("Export BLOODHUNT session",json.dumps(state,indent=2),"bloodhunt_session.json","application/json")

@st.fragment(run_every="30s")
def scheduled_panel():
    st.subheader("Autonomous BLOODHUNT")
    st.caption("Independent public paper account · GitHub schedules every 15 minutes, not a guaranteed real-time service.")
    state=remote()
    if state:
        stamp=(state.get("telemetry") or {}).get("at") or state.get("last_scan")
        if stamp:
            age=max(0,(datetime.now(timezone.utc)-datetime.fromisoformat(stamp)).total_seconds())
            st.caption(f"Last recorded attempt: {int(age//60)} min ago")
            if age>1800:
                st.warning("No recorded attempt in over 30 minutes. Check GitHub Actions for a delayed, disabled or failed run.")
        else:
            st.warning("No scheduled scan recorded yet. Open the workflow and select Run workflow on main.")
        display_scan(state)
        metrics(state,"Scheduled")
        pool_chart(state.get("candidates",[]))
    else:
        st.warning("Could not read scheduled ledger. Retrying automatically; check workflow for details.")
    st.markdown("[Open or pause BLOODHUNT workflow]("+WORKFLOW+")")
    st.caption("This panel checks the public ledger every 30 seconds. It does not start or stop the GitHub workflow.")

def scanner():
    st.markdown("### 🦇 BLOODHUNT / DEX RADAR")
    st.caption("New and trending pools · Solana / Ethereum / Base · not exclusively meme coins")
    st.warning("PAPER ONLY. Screening is not a contract audit or rug-pull guarantee. No wallet or blockchain trades.")
    if "bloodhunt" not in st.session_state:
        st.session_state.bloodhunt=fresh()
    st.caption("Independent $50 virtual account · $5 entry · two positions · assumed 0.5% fee and 2% slippage per side.")
    session_panel()
    scheduled_panel()
