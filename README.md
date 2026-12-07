# Project Atlas AI

Paper-only Streamlit simulator. No brokerage connection, credentials, or live orders.

## Run
Install Python 3.11+, then:
```bash
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Or deploy via https://share.streamlit.io/ using this repository, the desired branch, and app.py.

## Rules
$50 virtual cash, SPY and QQQ, one open position, $10 maximum entry, fractional shares, no leverage. Daily adjusted price history via yfinance. The 50-day SMA above the 200-day SMA permits entry, and a 50-day SMA at or below the 200-day SMA permits exit. The button evaluates only once per symbol per bar per session. No unattended scheduling.

## Limitations
Data may be delayed or unavailable. Missing or stale data blocks evaluation. Today's potentially incomplete daily bar is excluded. The last available adjusted close is only an accounting reference and cannot represent a realistic fill after observing the signal. No fees or slippage are modeled. Portfolio state is session-only; it can disappear on restart. Not investment advice or a validated trading strategy.
