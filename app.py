import math
from datetime import datetime, timezone
import pandas as pd
import streamlit as st
import yfinance as yf

SYMBOLS = ("SPY", "QQQ")
START = 50.0
LIMIT = 10.0

st.set_page_config(page_title="Project Atlas AI", page_icon="📈")
st.title("📈 PROJECT ATLAS AI")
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
st.subheader("Virtual portfolio")
st.metric("Virtual cash", f"${s.cash:.2f}")
if all(data[symbol] is not None for symbol in s.positions):
    equity = s.cash + sum(q * data[symbol]["price"] for symbol, q in s.positions.items())
    st.metric("Estimated equity", f"${equity:.2f}", f"${equity-START:.2f} vs starting cash")
else:
    st.warning("Equity unavailable: missing position price.")
st.caption("Session only: reconnecting or restarting may erase your portfolio.")
st.subheader("Daily watchlist")
for symbol, item in data.items():
    st.write(f"**{symbol}**")
    if item is None:
        st.warning("Missing, stale or insufficient price history.")
        continue
    st.write(f"Bar: {item['date']} | Adjusted close: ${item['price']:.2f}")
    st.write(f"SMA50: {item['fast']:.2f} | SMA200: {item['slow']:.2f}")
    st.write("Bullish" if item["fast"] > item["slow"] else "Not bullish")

st.subheader("Paper trading")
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

st.subheader("Positions")
st.write(s.positions or "No paper positions.")
st.subheader("Trading activity")
if s.history:
    st.dataframe(pd.DataFrame(s.history), hide_index=True)
else:
    st.write("No simulated trades yet.")
if st.checkbox("Confirm reset of virtual account"):
    if st.button("Reset to $50"):
        for key in ["cash", "positions", "history", "processed", "notice"]:
            del s[key]
        st.rerun()
st.caption("Manual simulation at an already observed reference close — not a realistic execution model or backtest.")
