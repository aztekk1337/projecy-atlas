import math
import time
import re
from datetime import datetime, timezone
import pandas as pd
import streamlit as st
import json
from urllib.request import urlopen
import plotly.graph_objects as go
from market_data import quote, valid_symbol
from paper_engine import fresh, execute, evaluate, scan, positive

SYMBOLS = ("SPY", "QQQ", "AAPL", "NVDA", "BTC-USD", "ETH-USD")
START = 50.0
LIMIT = 10.0

st.set_page_config(page_title="Project Atlas | AZTEKK", page_icon="🦇", layout="wide")
st.markdown("""<style>
.stApp {background: radial-gradient(ellipse at 85% 12%, #400911 0%, transparent 38%), radial-gradient(ellipse at 5% 65%, #20040a 0%, transparent 42%), #070509; color:#f3e7e9;}
.stApp::before {content:""; position:fixed; inset:0; pointer-events:none; opacity:.45; background-image:radial-gradient(1px 1px at 30px 40px,#fa405f 95%,transparent),radial-gradient(1px 1px at 110px 150px,#a33148 95%,transparent),radial-gradient(1px 1px at 180px 70px,#ffffff 95%,transparent);background-size:220px 190px;}
.block-container {max-width:1080px;padding-top:2rem;padding-bottom:3rem;position:relative;}
[data-testid="stHeader"] {background:transparent;}
.atlas-hero {position:relative;overflow:hidden;border:1px solid #57212d;border-radius:5px;padding:32px 25px;background:linear-gradient(125deg,#210b14 0%,#0e080d 65%,#380812 100%);margin-bottom:18px;}
.atlas-orbit {position:absolute;width:190px;height:190px;right:-25px;top:-45px;border:1px solid #e0475577;border-radius:50%;box-shadow:0 0 0 22px #b720351b,0 0 0 42px #b7203510;pointer-events:none;}
.atlas-orbit::after {content:"";position:absolute;inset:39px;border-radius:50%;background:radial-gradient(circle at 35% 35%,#ffd0bd,#b81f34 35%,#460710 70%);box-shadow:0 0 30px #f7404666;}
.atlas-kicker {color:#ff6279;letter-spacing:.22em;font-size:.72rem;font-weight:700;}
.atlas-name {position:relative;font-size:clamp(2rem,6vw,3.8rem);font-weight:800;font-family:Georgia,serif;letter-spacing:.045em;line-height:1.05;text-shadow:0 0 24px #b7203555;margin:14px 0;color:#fff1ee;}
.atlas-tag {position:relative;color:#d2a7af;font-size:.9rem;}
.atlas-pilot {display:inline-block;margin-top:20px;padding:7px 12px;border:1px solid #8c3645;border-radius:6px;color:#ffd4d9;font-size:.75rem;letter-spacing:.12em;}
.atlas-section {color:#ff8999;letter-spacing:.15em;font-size:.73rem;font-weight:700;margin:24px 0 9px;padding-top:12px;border-top:1px solid #57212d;}
[data-testid="stMetric"] {background:linear-gradient(140deg,#1e1017,#130a10);border:1px solid #50222c;border-radius:6px;padding:16px;}
[data-testid="stMetricValue"] {color:#ff8191;}
[data-testid="stVerticalBlockBorderWrapper"] {border-color:#57212d;}
.stButton button {border-radius:5px;border:1px solid #e44a60;background:#490d1c;color:#ffe5e9;font-weight:700;}
.stButton button:hover {background:#77172c;color:white;border-color:#ff9ba9;}
.stButton button:disabled {opacity:.48;}
@media(max-width:600px){.atlas-hero{padding:24px 18px}.atlas-orbit{opacity:.45;right:-70px}.block-container{padding-top:1rem}}
.atlas-hero::after {content:"";position:absolute;inset:7px;border:1px solid #9c273440;pointer-events:none;}
.atlas-sigil {position:relative;display:flex;align-items:center;gap:8px;color:#f16a7f;font-size:.8rem;letter-spacing:.19em;margin-top:12px;}
.atlas-bat {width:48px;height:24px;display:inline-block;vertical-align:middle;fill:#f16a7f;}
.atlas-orbit::before {content:"";position:absolute;inset:15px;border:1px dashed #ad354b77;border-radius:50%;transform:scaleY(.45) rotate(-28deg);}
.atlas-pilot {background:#1b090e;box-shadow:inset 0 0 14px #a6223820;}
.stButton button:focus-visible {outline:2px solid #ffb0bb;outline-offset:3px;}
.aztekk-watermark {position:fixed;right:18px;bottom:72px;z-index:9999;pointer-events:none;display:flex;align-items:center;gap:8px;background:#090509dc;border:1px solid #923044;border-radius:5px;padding:8px 12px;color:#ff8d9c;box-shadow:0 0 18px #b7203544; font:700 17px Georgia,serif;letter-spacing:.15em;text-shadow:0 0 12px #e52b48;}
.aztekk-watermark svg {width:30px;height:16px;fill:#ed4760;}
@media(max-width:600px){.aztekk-watermark{right:8px;bottom:calc(65px + env(safe-area-inset-bottom, 0px));font-size:10px;padding:4px 6px;gap:4px;opacity:.9}.aztekk-watermark svg{width:17px;height:10px}.atlas-hero{padding:17px 13px;margin-bottom:0}.atlas-name{font-size:clamp(1.65rem,7vw,2.5rem);margin:9px 0}.atlas-sigil{margin-top:8px}.atlas-pilot{margin-top:12px}.atlas-section{margin:12px 0 5px}.block-container{padding-top:2.5rem;padding-bottom:6rem}[data-testid="stVerticalBlock"]{gap:.65rem}}
</style>""", unsafe_allow_html=True)
st.markdown("""
<div class="aztekk-watermark" aria-label="Aztekk logo"><svg viewBox="0 0 80 40" aria-hidden="true"><path d="M40 14L35 5L34 16C24 4 14 3 0 5C9 12 9 21 7 30C19 21 26 25 30 34L40 27L50 34C54 25 61 21 73 30C71 21 71 12 80 5C66 3 56 4 46 16L45 5Z"/></svg>AZTEKK</div>
<div class="atlas-hero">
<div class="atlas-orbit"></div>
<div class="atlas-kicker">✦ ATLAS SYSTEMS / CRIMSON PROTOCOL</div>
<div class="atlas-name">PROJECT ATLAS</div>
<div class="atlas-tag">Nocturnal Market Intelligence · Blood Moon Terminal</div>
<div class="atlas-sigil"><svg class="atlas-bat" viewBox="0 0 80 40" aria-hidden="true"><path d="M40 14L35 5L34 16C24 4 14 3 0 5C9 12 9 21 7 30C19 21 26 25 30 34L40 27L50 34C54 25 61 21 73 30C71 21 71 12 80 5C66 3 56 4 46 16L45 5Z"/></svg> BLOOD MOON EDITION</div>
<div class="atlas-pilot">COMMANDER / AZTEKK</div>
</div>
""", unsafe_allow_html=True)
from atlas_seasons import seasonal_controls
seasonal_controls()

st.markdown("""<style>
.st-key-atlas_module [role="radiogroup"]{display:flex;flex-wrap:nowrap;gap:6px}
.st-key-atlas_module [role="radiogroup"] label{flex:1;min-width:0;justify-content:center;background:#170a12;border:1px solid #612335;border-radius:5px;padding:8px 5px}
.st-key-atlas_module [role="radiogroup"] label:has(input:checked){background:linear-gradient(135deg,#521224,#260b19);border-color:#f36b82;box-shadow:0 0 15px #ed31562a}
@media(max-width:600px){.st-key-atlas_module [role="radiogroup"] label{padding:7px 2px;gap:3px}.st-key-atlas_module [role="radiogroup"] label p{font-size:12px}}
</style>""", unsafe_allow_html=True)
from atlas_mobile import apply_mobile_styles
apply_mobile_styles()
module = st.radio("Command center", ["ATLAS", "BLOODHUNT", "ORACLE"],
                  horizontal=True, key="atlas_module", label_visibility="collapsed")
st.caption("Switching modules pauses session scanners. GitHub schedules stay active.")
# Keep research preferences across module switches, but never silently re-arm orders.
if module != "ATLAS":
    for key in ("atlas_watchlist", "atlas_ticker", "atlas_chart_range", "atlas_chart_style", "atlas_intraday"):
        if key in st.session_state:
            st.session_state[key] = st.session_state[key]
    st.session_state["atlas_auto"] = False
    st.session_state.pop("atlas_attempt", None)
    st.session_state.pop("atlas_replay_source", None)
if module != "BLOODHUNT":
    st.session_state["bloodhunt_auto"] = False
    st.session_state.pop("bloodhunt_attempt", None)
if module != "ORACLE":
    for key in ("oracle_asset", "oracle_horizon", "oracle_demo"):
        if key in st.session_state:
            st.session_state[key] = st.session_state[key]

def section(label, title):
    st.markdown(f'<div class="atlas-section">{label}</div>', unsafe_allow_html=True)
    st.subheader(title)

st.success("PAPER ONLY — no brokerage connection or live orders")
if module == "ATLAS":
    with st.expander("Simulation limitations"):
        st.warning("Completed daily reference prices, not real fills. Fees, slippage and corporate actions are not modeled.")
if "atlas_account" not in st.session_state:
    st.session_state.atlas_account = fresh()
    # Migrate earlier session-only portfolio if present.
    for key in ("cash", "positions", "history"):
        if key in st.session_state:
            st.session_state.atlas_account[key] = st.session_state[key]
    old = st.session_state.get("processed", set())
    for symbol, day in old:
        current = st.session_state.atlas_account["processed"].get(symbol, "")
        st.session_state.atlas_account["processed"][symbol] = max(current, day)
if "atlas_notice" not in st.session_state:
    st.session_state.atlas_notice = ""
account = st.session_state.atlas_account

@st.cache_data(ttl=300, show_spinner=False, max_entries=64)
def cached_quote(symbol):
    return quote(symbol)

@st.cache_data(ttl=60, show_spinner=False)
def scheduled_account():
    # This is a separate, public, demonstration-only ledger.
    try:
        url = "https://raw.githubusercontent.com/aztekk1337/projecy-atlas/atlas-paper-state/ledger.json"
        with urlopen(url, timeout=5) as response:
            return json.loads(response.read(2_000_000))
    except Exception:
        return None

def chart(item, symbol, days, candles):
    full = item["chart"]
    frame = full.loc[full.index >= full.index[-1] - pd.Timedelta(days=days)]
    fig = go.Figure()
    if candles:
        fig.add_trace(go.Candlestick(x=frame.index, open=frame.Open, high=frame.High, low=frame.Low, close=frame.Close, name="Adjusted OHLC", increasing_line_color="#42c6a5", decreasing_line_color="#f34b65"))
    else:
        fig.add_trace(go.Scatter(x=frame.index, y=frame.Close, name="Adjusted close", mode="lines", line=dict(color="#ff657a", width=2)))
    for col, color in (("SMA50", "#e4b35f"), ("SMA200", "#a782d1")):
        fig.add_trace(go.Scatter(x=frame.index, y=frame[col], mode="lines", name=col, line=dict(color=color, width=1.5)))
    fig.update_layout(template="plotly_dark", paper_bgcolor="#100910", plot_bgcolor="#100910", font=dict(color="#f3e7e9"), margin=dict(l=10,r=10,t=10,b=10), height=330, uirevision=f'{symbol}-{days}-{candles}', xaxis_rangeslider_visible=False, hovermode="x unified", legend=dict(orientation="h", y=1.02, x=0), yaxis=dict(side="right", gridcolor="#39202b", tickprefix="$"), xaxis=dict(gridcolor="#39202b"))
    st.plotly_chart(fig, use_container_width=True, config={"displaylogo": False, "scrollZoom": False, "responsive": True})

def scan_status(label, active=False):
    from bloodhunt_ui import radar
    st.markdown("**"+label+"**")
    radar(active)

@st.fragment(run_every="5s")
def terminal():
    section("01 / TELEMETRY", "Virtual portfolio")
    auto = st.toggle("Auto scan while this session is connected", value=False, key="atlas_auto")
    watchlist_text = st.text_input("Auto watchlist (comma separated, up to 8 tickers)", ", ".join(SYMBOLS), key="atlas_watchlist")
    watchlist = list(dict.fromkeys(x.strip().upper() for x in watchlist_text.split(",") if x.strip()))
    watchlist_valid = 0 < len(watchlist) <= 8 and all(valid_symbol(x) for x in watchlist)
    if not watchlist_valid:
        st.warning("Enter 1–8 valid tickers. Auto scan is paused.")
    status = st.empty()
    now = time.monotonic()
    last = st.session_state.get("atlas_attempt")
    remaining = max(0, 60-(now-last)) if last is not None else 0
    if auto and watchlist_valid and remaining <= 0:
        symbols = list(dict.fromkeys([*account["positions"], *watchlist]))
        with status.container():
            scan_status("SCANNING / ANALYZING DAILY BARS", True)
        before = len(account["history"])
        try:
            quotes = {x: cached_quote(x)[0] for x in symbols}
            decisions = scan(account, quotes, watchlist)
            unavailable = sum(q is None for q in quotes.values())
            outcome = "FEED ERROR" if unavailable == len(symbols) else (
                "PAPER ORDER RECORDED" if len(account["history"]) > before else "NO NEW ORDER")
            event = {"at":datetime.now(timezone.utc).isoformat(), "status":outcome,
                     "checked":len(symbols), "unavailable":unavailable,
                     "orders":len(account["history"])-before, "decisions":decisions}
        except Exception as exc:
            event = {"at":datetime.now(timezone.utc).isoformat(), "status":"SCAN ERROR",
                     "checked":None, "unavailable":None, "orders":len(account["history"])-before,
                     "decisions":{"Error":type(exc).__name__}}
        events = st.session_state.get("atlas_scan_events", [])
        st.session_state.atlas_scan_events = ([event]+events)[:20]
        st.session_state.atlas_attempt = time.monotonic()
        remaining = 60
    with status.container():
        if auto and watchlist_valid:
            scan_status("AUTO ARMED / HOLDING" if account["positions"] else "AUTO ARMED / WAITING")
            seconds = math.ceil(remaining)
            st.caption(f"Next session scan in about {seconds//60}:{seconds%60:02d}")
            st.progress(min(1.0, max(0.0, 1-remaining/60)))
        else:
            st.markdown("**IDLE / AUTO SCAN PAUSED**")
    st.caption("Dashboard refreshes every 5 seconds while connected; daily-bar scans approximately every 60 seconds. Quotes are cached for 5 minutes; each symbol is evaluated at most once per daily bar.")
    events = st.session_state.get("atlas_scan_events", [])
    if events:
        latest = events[0]
        st.caption(f"Last attempt (UTC): {latest['at']} · {latest['status']}")
        a,b,c = st.columns(3)
        a.metric("Tickers checked", latest["checked"] if latest["checked"] is not None else "—")
        b.metric("Unavailable", latest["unavailable"] if latest["unavailable"] is not None else "—")
        c.metric("Paper orders", latest["orders"])
        with st.expander("Latest scan decisions", expanded=True):
            for ticker, decision in latest["decisions"].items():
                st.write(f"{ticker}: {decision}")
        with st.expander("Recent scanner activity"):
            st.dataframe(pd.DataFrame([{k:v for k,v in e.items() if k!="decisions"} for e in events]), hide_index=True)
    else:
        st.caption("No session scan recorded yet. Arm auto scan to begin.")
    symbol = st.text_input("Market ticker", "SPY", key="atlas_ticker").strip().upper()
    item, problem = cached_quote(symbol) if valid_symbol(symbol) else (None, "Enter a valid ticker.")
    a,b = st.columns(2)
    a.metric("Virtual cash", f"${account['cash']:,.2f}")
    marks = {x: cached_quote(x)[0] for x in account["positions"]}
    if all(marks.values()):
        equity = account["cash"] + sum(q * marks[x]["price"] for x,q in account["positions"].items())
        b.metric("Estimated equity", f"${equity:,.2f}", f"${equity-START:+.2f}")
    else:
        b.metric("Estimated equity", "Unavailable")
    section("02 / MARKET SCANNER", "Asset research")
    if st.toggle("Show intraday reference", value=False, key="atlas_intraday"):
        from live_ui import show_reference
        show_reference(symbol)
    if item:
        st.metric(symbol, f"${item['price']:,.6g}")
        st.caption("Adjusted daily close • "+item["date"]+" • USD")
        span = st.radio("Daily chart range", ["1M","3M","6M","1Y"], index=1, horizontal=True, key="atlas_chart_range")
        candles = st.radio("Chart style", ["Candles","Line"], horizontal=True, key="atlas_chart_style") == "Candles"
        chart(item, symbol, {"1M":30,"3M":90,"6M":180,"1Y":365}[span], candles)
        if positive(item["fast"]) and positive(item["slow"]):
            st.write(f"SMA 50: {item['fast']:.4g} | SMA 200: {item['slow']:.4g}")
            st.write("Trend: "+("Bullish" if item["fast"] > item["slow"] else "Not bullish"))
        else:
            st.info("Insufficient history for trend signal; manual practice only.")
    else:
        st.warning(problem)
    section("03 / CRIMSON SIMULATION BAY", "Paper trading")
    st.caption("$10 maximum entry • one position • no leverage")
    if st.session_state.atlas_notice:
        st.info(st.session_state.atlas_notice)
    amount = st.number_input("Virtual buy amount ($)", min_value=.01, max_value=LIMIT, value=LIMIT, step=.5)
    a,b,c = st.columns(3)
    if a.button("Paper BUY", disabled=auto or item is None or bool(account["positions"]) or amount>account["cash"]):
        st.session_state.atlas_notice = execute(account,symbol,item,"BUY",amount)
        st.rerun()
    if b.button("Paper SELL", disabled=auto or item is None or symbol not in account["positions"]):
        st.session_state.atlas_notice = execute(account,symbol,item,"SELL")
        st.rerun()
    if c.button("Evaluate signal", disabled=auto or item is None):
        st.session_state.atlas_notice = evaluate(account,symbol,item)
        st.rerun()
    section("04 / ASSET MANIFEST","Positions")
    if account["positions"]:
        st.dataframe(pd.DataFrame([{"Ticker":x,"Shares":q,"Reference price":marks[x]["price"] if marks[x] else None} for x,q in account["positions"].items()]), hide_index=True)
    else:
        st.write("No paper positions.")
    section("05 / NIGHT LOG","Trading activity")
    if account["history"]:
        history=pd.DataFrame(list(reversed(account["history"])))
        st.dataframe(history, hide_index=True)
        st.download_button("Export trade log (CSV)", history.to_csv(index=False), "atlas_paper_trades.csv","text/csv")
    else:
        st.write("No simulated trades yet.")
    st.download_button("Download session account backup", json.dumps(account,indent=2), "atlas_session.json","application/json")
    st.caption("Session account may reset when you disconnect; the separate scheduled demo ledger below is persistent.")
    if st.checkbox("Confirm reset", disabled=auto) and st.button("Reset to $50", disabled=auto):
        st.session_state.atlas_account = fresh()
        st.session_state.atlas_notice = ""
        for key in ("atlas_scan_events", "atlas_attempt"):
            st.session_state.pop(key, None)
        st.rerun()

@st.fragment(run_every="30s")
def scheduled_panel():
    section("06 / AUTONOMOUS NIGHT WATCH", "Scheduled paper account")
    st.caption("Separate public demo account. GitHub Actions can scan a fixed watchlist when Streamlit is closed. Its simulated ledger is public; no private session trades or credentials are written.")
    remote = scheduled_account()
    if remote:
        st.metric("Scheduled virtual cash", f"${remote['cash']:,.2f}")
        stamp = remote.get("last_scan")
        st.write("Last completed scan (UTC):", stamp or "Not run")
        if stamp:
            try:
                age = max(0, (datetime.now(timezone.utc)-datetime.fromisoformat(stamp)).total_seconds())
                st.caption(f"Last completed scan: {int(age//60)} minutes ago")
                if age > 26*3600:
                    st.warning("No completed scan in over 26 hours. Check GitHub Actions for delays or failures.")
            except (ValueError, TypeError):
                st.caption("Scan timestamp unavailable.")
        st.write("Open positions:", remote.get("positions",{}))
        st.write("Last decisions:", remote.get("decisions",{}))
        if remote.get("history"):
            st.dataframe(pd.DataFrame(remote["history"]), hide_index=True)
    else:
        st.info("Scheduled ledger unavailable or not initialized.")
    st.markdown("[View Atlas workflow runs](https://github.com/aztekk1337/projecy-atlas/actions/workflows/atlas-paper.yml)")
    st.caption("Public ledger refreshes every 30 seconds (60-second cache). Scheduled scan: once daily; exact timing not guaranteed.")
    st.caption("To pause unattended scans, disable the Atlas scheduled workflow in GitHub Actions. The session toggle only controls this browser's separate paper account.")
    st.caption("AZTEKK // CRIMSON PROTOCOL · PAPER ONLY")

if module == "ATLAS":
    if st.checkbox("Open fast paper replay", key="atlas_replay_open"):
        from atlas_replay import replay_panel
        replay_panel()
    else:
        st.session_state.pop("atlas_replay_source", None)
    terminal()
    scheduled_panel()
elif module == "BLOODHUNT":
    section("02 / BLOODHUNT", "On-chain intelligence")
    from bloodhunt_ui import scanner
    scanner()
else:
    from oracle_ui import oracle_panel
    oracle_panel()
