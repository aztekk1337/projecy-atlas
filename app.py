
import streamlit as st
import pandas as pd
import numpy as np

st.set_page_config(
    page_title="Project Atlas AI",
    page_icon="📈",
    layout="centered"
)

# Demo-only dashboard
st.markdown("""
<style>
    .block-container {
        padding-top: 1.5rem;
        max-width: 900px;
    }
    div[data-testid="stMetric"] {
        background: rgba(120,120,120,0.08);
        padding: 15px;
        border-radius: 12px;
    }
</style>
""", unsafe_allow_html=True)

st.title("📈 PROJECT ATLAS AI")
st.caption("DAILY STOCK TRADING SYSTEM • PAPER MODE")

st.success("SIMULATION ONLY — NO LIVE ORDERS")

# Virtual portfolio settings
STARTING_CAPITAL = 50.00

if "cash" not in st.session_state:
    st.session_state.cash = STARTING_CAPITAL

if "positions" not in st.session_state:
    st.session_state.positions = {}

if "history" not in st.session_state:
    st.session_state.history = []

# Clearly labeled placeholder data
prices = {
    "SPY": 600.00,
    "QQQ": 520.00
}

st.info(
    "Demo dashboard: displayed stock prices and signals "
    "are placeholders, not live market data."
)

# Portfolio overview
invested = sum(
    shares * prices.get(symbol, 0)
    for symbol, shares in st.session_state.positions.items()
)

portfolio_value = st.session_state.cash + invested

col1, col2 = st.columns(2)

col1.metric("Virtual portfolio", f"${portfolio_value:.2f}")
col2.metric("Available cash", f"${st.session_state.cash:.2f}")

st.divider()

# Watchlist
st.subheader("📊 Market Watchlist")

for symbol in ["SPY", "QQQ"]:
    st.markdown(f"### {symbol}")
    st.write("Status: Awaiting real market data")
    st.write("Strategy: Daily trend following")
    st.write("Signal: Not available yet")

st.divider()

# Portfolio details
st.subheader("💼 Your Positions")

if st.session_state.positions:
    for symbol, shares in st.session_state.positions.items():
        st.write(f"{symbol}: {shares:.4f} shares")
else:
    st.write("No open positions.")

st.divider()

# Strategy configuration
st.subheader("⚙️ Atlas Configuration")

st.write("Trading timeframe: Daily")
st.write("Strategy: 50-day / 200-day trend")
st.write("Maximum position: $10")
st.write("Maximum positions: 1")
st.write("Leverage: Disabled")
st.write("Live trading: Disabled")

st.divider()

# Activity
st.subheader("📋 Trading Activity")

if st.session_state.history:
    st.dataframe(
        pd.DataFrame(st.session_state.history),
        use_container_width=True
    )
else:
    st.write("No simulated trades yet.")

st.caption("PROJECT ATLAS AI • VERSION 1.0 • DEMO")
