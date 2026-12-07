# Project Atlas | AZTEKK — Crimson Protocol

**Paper simulation only.** No broker, credentials, or live order execution.

## Run
Python 3.11+, then `python -m pip install -r requirements.txt` and `python -m streamlit run app.py`. Streamlit Community Cloud uses main / app.py after merge.

## Two separate paper accounts
- Session account: $50 virtual starting cash; manual buys/sells, evaluate a daily signal, or enable auto scan while the browser session is connected. Scan refreshes about every 60 seconds with cached market data; the watchlist accepts up to 8 USD-quoted tickers. Download the session backup and trade log; the session itself can reset. Switch the toggle off to pause.
- Scheduled demonstration account: $50 virtual cash, same one-position/$10 entry/no-leverage rules, separate public `atlas-paper-state/ledger.json`. It never contains session trades or secrets. GitHub Actions is configured for 14:17 UTC daily on main, and also supports Run workflow. Runs can be delayed or disabled by GitHub; permission to push to the state branch is required. Disable the Atlas paper bot workflow to pause unattended scans. Default watchlist: SPY, QQQ, AAPL, NVDA, BTC-USD, ETH-USD; edit SYMBOLS in market_data.py to change it.
- Both use the same deterministic 50/200-day trend rule. No guaranteed profits. No leverage or shorts. One signal evaluation per symbol per completed daily bar. Data may be delayed/unavailable. Adjusted closing prices are simplified accounting references, not executable prices; no slippage, commissions or corporate actions are modeled. No automatic execution on a live account.

## Tests
Run `python -m unittest discover -v`. GitHub Actions also compiles the Python modules and runs offline engine and Streamlit smoke tests before the scheduled scan. These do not validate actual market-data availability or all deployment/UI behavior.
