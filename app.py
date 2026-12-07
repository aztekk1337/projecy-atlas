import math
from datetime import datetime, timezone
import pandas as pd
import streamlit as st
import yfinance as yf

SYMBOLS = ("SPY", "QQQ")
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
@media(max-width:600px){.aztekk-watermark{right:12px;bottom:76px;font-size:14px;padding:7px 9px;}}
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
def section(label, title):
    st.markdown(f'<div class="atlas-section">{label}</div>', unsafe_allow_html=True)
    st.subheader(title)

st.success("PAPER ONLY — no brokerage connection or live orders")
st.caption("Daily 50/200-day trend • simulated fractional shares")
st.warning("Prices may be delayed. Simulation ignores fees and slippage; results are not predictions.")
for key, default in {"cash": START, "positions": {}, "history": [], "processed": set(), "notice": ""}.items():
    if key not in st.session_state:
        st.session_state[key] = default
s = st.session_state

@st.cache_data(ttl=900)
def study(symbol):
    try:
        data = yf.Ticker(symbol).history(period="2y", interval="1d", auto_adjust=True)
        close = pd.to_numeric(data["Close"], errors="coerce").dropna().sort_index()
        # Exclude today's possibly incomplete US market bar.
        today = pd.Timestamp.now(tz="America/New_York").date()
        close = close[close.index.date < today]
        if len(close) < 200:
            return None
        age = (today - close.index[-1].date()).days
        if age > 7:
            return None
        price, fast, slow = float(close.iloc[-1]), float(close.tail(50).mean()), float(close.tail(200).mean())
        if not all(math.isfinite(v) and v > 0 for v in (price, fast, slow)):
            return None
        return dict(price=price, fast=fast, slow=slow, date=str(close.index[-1].date()))
    except Exception:
        return None

data = {symbol: study(symbol) for symbol in SYMBOLS}
missing = any(data[symbol] is None for symbol in SYMBOLS)
section("01 / TELEMETRY", "Virtual portfolio")
metrics = st.columns(2)
metrics[0].metric("Virtual cash", f"${s.cash:.2f}")
if all(data[symbol] is not None for symbol in s.positions):
    equity = s.cash + sum(q * data[symbol]["price"] for symbol, q in s.positions.items())
    metrics[1].metric("Estimated equity", f"${equity:.2f}", f"${equity-START:.2f} vs starting cash")
else:
    st.warning("Equity unavailable: missing position price.")
st.caption("Session only: reconnecting or restarting may erase your portfolio.")
section("02 / MARKET SCANNER", "Daily watchlist")
for symbol, item in data.items():
    st.write(f"**{symbol}**")
    if item is None:
        st.warning("Missing, stale or insufficient price history.")
        continue
    st.write(f"Bar: {item['date']} | Adjusted close: ${item['price']:.2f}")
    st.write(f"SMA50: {item['fast']:.2f} | SMA200: {item['slow']:.2f}")
    st.write("Bullish" if item["fast"] > item["slow"] else "Not bullish")

section("03 / CRIMSON SIMULATION BAY", "Paper trading")
st.write("$10 maximum entry • one open position • no leverage")
symbol = st.selectbox("Symbol to evaluate", SYMBOLS)
if s.notice:
    st.info(s.notice)
if st.button("Evaluate daily signal", disabled=missing):
    item = data[symbol]
    key = (symbol, item["date"])
    if key in s.processed:
        s.notice = "Already evaluated this daily bar."
    else:
        s.processed.add(key)
        bullish = item["fast"] > item["slow"]
        price = item["price"]
        side = None
        if symbol in s.positions and not bullish:
            shares = s.positions.pop(symbol)
            amount = shares * price
            s.cash += amount
            side = "SELL"
        elif bullish and not s.positions and s.cash > 0:
            amount = min(LIMIT, s.cash)
            shares = amount / price
            s.cash -= amount
            s.positions[symbol] = shares
            side = "BUY"
        if side:
            s.history.append(dict(time=datetime.now(timezone.utc).isoformat(), bar=item["date"], symbol=symbol, side=side, shares=shares, price=price, amount=amount))
            s.notice = f"Simulated {side}: {shares:.6f} {symbol}"
        else:
            s.notice = "No simulated trade under the current rules."
    st.rerun()

section("04 / ASSET MANIFEST", "Positions")
st.write(s.positions or "No paper positions.")
section("05 / NIGHT LOG", "Trading activity")
if s.history:
    st.dataframe(pd.DataFrame(s.history), hide_index=True)
else:
    st.write("No simulated trades yet.")
if st.checkbox("Confirm reset of virtual account"):
    if st.button("Reset to $50"):
        for key in ["cash", "positions", "history", "processed", "notice"]:
            del s[key]
        st.rerun()
st.caption("AZTEKK // CRIMSON PROTOCOL · PAPER ONLY")
st.caption("Manual simulation at an already observed reference close — not a realistic execution model or backtest.")
