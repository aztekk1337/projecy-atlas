"""Oracle read-only research predictions and market display; no contract settlement or execution."""
import streamlit as st
from live_ui import oracle_live
from oracle_prediction_ui import prediction_panel
from oracle_chart import tradingview_panel
import plotly.graph_objects as go

ASSETS = ("BTC", "ETH", "SOL", "XRP")
HORIZONS = ("15 minutes", "1 hour", "Daily")
# Fixed synthetic values, not crypto prices, live markets, or model outputs.
DEMO_PATH = (100, 100.2, 99.9, 100.4, 100.1, 100.5, 100.3, 100.8,
             100.6, 100.9, 100.7, 101.1, 100.8, 101.3, 101.2, 101.5)

def preview_chart():
    fig = go.Figure(go.Scatter(
        x=list(range(len(DEMO_PATH))), y=DEMO_PATH, mode="lines",
        name="Synthetic series", line=dict(color="#dc4565", width=3),
        fill="tozeroy", fillcolor="rgba(190,40,75,.12)",
        hovertemplate="Demo index: %{y:.2f}<extra></extra>"))
    fig.add_hline(y=100.8, line_dash="dot", line_color="#b79ae8",
                  annotation_text="Example threshold")
    fig.update_layout(template="plotly_dark", paper_bgcolor="#100912",
                      plot_bgcolor="#100912", height=265, showlegend=False,
                      margin=dict(l=10,r=12,t=22,b=12),
                      xaxis=dict(title="Illustrative sample", showgrid=False),
                      yaxis=dict(title="Demo index", range=[99.6,101.8], gridcolor="#382133"),
                      font=dict(color="#e9d6e4"))
    return fig

def oracle_panel():
    st.markdown("""<style>
    .oracle-hero{position:relative;overflow:hidden;border:1px solid #794052;border-radius:6px;padding:22px 18px;background:radial-gradient(ellipse at 90% 15%,#44213d 0%,transparent 55%),linear-gradient(135deg,#220a16,#0e0812);margin-bottom:4px}
    .oracle-hero::after{content:"";position:absolute;inset:6px;border:1px solid #ad688233;pointer-events:none}
    .oracle-overline{position:relative;z-index:1;color:#e2a0bb;font-size:.69rem;letter-spacing:.19em;font-weight:700}
    .oracle-title{position:relative;z-index:1;font:700 clamp(1.7rem,6vw,3rem) Georgia,serif;letter-spacing:.05em;color:#fff0f5;margin:9px 0;text-shadow:0 0 18px #d66c8a66}
    .oracle-sub{position:relative;z-index:1;color:#dcc2d4;font-size:.85rem;max-width:75%}
    .oracle-seal{position:absolute;width:116px;height:116px;right:12px;top:13px;border:1px solid #a5668e88;border-radius:50%;box-shadow:0 0 0 12px #ad668211,0 0 35px #bd668433;display:grid;place-items:center}
    .oracle-seal::before{content:"";width:77px;height:77px;position:absolute;border:1px dashed #c98baa99;border-radius:50%;animation:oracle-orbit 25s linear infinite}
    .oracle-seal::after{content:"";width:35px;height:35px;border:1px solid #f5a8c3;transform:rotate(45deg);box-shadow:0 0 20px #f8559588,inset 0 0 15px #f8559555;background:#42132a}
    @keyframes oracle-orbit{to{transform:rotate(360deg)}}
    @media(prefers-reduced-motion:reduce){.oracle-seal::before{animation:none}}
    .oracle-state{display:inline-block;position:relative;z-index:1;margin-top:14px;border:1px solid #9f657d;color:#f2bad1;border-radius:4px;padding:5px 8px;font-size:.65rem;letter-spacing:.12em;background:#1b0a15}
    .oracle-probs{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin:5px 0 10px}
    .oracle-prob{border:1px solid #593140;background:#170c16;border-radius:5px;padding:12px}
    .oracle-prob small{display:block;font-size:.72rem;color:#d8bdcc;overflow-wrap:anywhere;line-height:1.3}
    .oracle-prob strong{display:block;font-size:clamp(1.7rem,5vw,2.5rem);font-variant-numeric:tabular-nums}
    .oracle-meter{height:7px;border-radius:5px;overflow:hidden;display:flex;background:#321723;margin-bottom:6px}
    .oracle-meter i{display:block;height:100%}
    @media(max-width:600px){.oracle-hero{padding:17px 13px}.oracle-seal{opacity:.42;right:-19px;width:104px;height:104px}.oracle-sub{max-width:83%}.oracle-prob{padding:9px}.oracle-probs{gap:7px}.oracle-overline{font-size:.63rem;letter-spacing:.1em}.oracle-title{font-size:clamp(1.45rem,6.5vw,2.2rem)}.oracle-state{letter-spacing:.06em}}
    </style>
    <div class="oracle-hero">
    <div class="oracle-seal" aria-hidden="true"></div>
    <div class="oracle-overline">03 / AZTEKK SYSTEMS · DIVINATION PROTOCOL</div>
    <div class="oracle-title">PROJECT ORACLE</div>
    <div class="oracle-sub">Cryptocurrency prediction intelligence · Event contract research</div>
    <div class="oracle-state">◈ DATA TERMINAL / RESEARCH MODEL V1</div>
    </div>""",unsafe_allow_html=True)
    st.info("Research model active when sufficient fresh data is available. Kalshi outcome prediction, paper settlement and real orders are disabled.")
    a,b=st.columns(2)
    a.selectbox("Asset", ASSETS, key="oracle_asset")
    b.selectbox("Contract horizon preview", HORIZONS, key="oracle_horizon")
    demo=st.toggle("Show illustrative demo values",value=False,key="oracle_demo")
    st.markdown("#### 01 / Contract radar")
    asset=st.session_state.oracle_asset
    horizon=st.session_state.oracle_horizon
    st.markdown(f"**{asset} · {horizon}**")
    if demo:
        st.caption("Illustrative contract type; not a live contract.")
    if demo:
        st.markdown("""<div class="oracle-probs">
        <div class="oracle-prob"><small>DEMO YES PROBABILITY</small><strong style="color:#55d4af">64%</strong></div>
        <div class="oracle-prob"><small>DEMO NO PROBABILITY</small><strong style="color:#ff667c">36%</strong></div>
        </div><div class="oracle-meter" aria-label="Example YES 64 percent, NO 36 percent"><i style="width:64%;background:#55d4af"></i><i style="width:36%;background:#e84d6b"></i></div>""",unsafe_allow_html=True)
        a,b=st.columns(2)
        a.metric("Example market YES price","59¢")
        b.metric("Example expiration","08:42")
        st.caption("Fixed mock values; not a forecast, actual quote, or running countdown. All assets share the same design fixture.")
        st.plotly_chart(preview_chart(),use_container_width=True,config={"displaylogo":False,"scrollZoom":False,"responsive":True})
        st.caption("Synthetic chart — not actual market data or projected prices.")
    else:
        oracle_live(asset,horizon)
        tradingview_panel(asset)
        prediction_panel(asset,horizon)
    st.markdown("#### 02 / Simulation bay")
    a,b=st.columns(2)
    a.metric("Example virtual bankroll","$50.00" if demo else "—")
    b.metric("Execution status","Disabled")
    st.caption("No account or order engine is initialized. Controls are placeholders.")
    a,b=st.columns(2)
    a.button("Paper YES",disabled=True,use_container_width=True)
    b.button("Paper NO",disabled=True,use_container_width=True)
    st.markdown("#### 03 / Intelligence report")
    a,b=st.columns(2)
    a.metric("Kalshi outcome accuracy","—")
    b.metric("Simulated P&L","—")
    st.caption("No official contract outcomes or simulated trades. Reference forecast results appear in the research panel above.")
    with st.expander("Engine readiness",expanded=True):
        st.write("○ Kalshi market discovery — implemented; operator authorization required")
        st.write("○ Crypto reference feed — implemented; provider availability varies")
        st.write("○ Reference-direction research model — experimental; not Kalshi settlement prediction")
        st.write("○ Paper execution & settlement — not implemented")
        st.write("○ Chronological reference-price validation — implemented; contract calibration pending")
    st.caption("ORACLE // AZTEKK · Phase 03: reference prediction research")
