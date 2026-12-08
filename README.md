# Project Atlas | AZTEKK — Crimson Protocol

**Paper simulation only.** No broker, credentials, or live order execution.

## Run
Python 3.11+, then `python -m pip install -r requirements.txt` and `python -m streamlit run app.py`. Streamlit Community Cloud uses main / app.py after merge.

## Two separate paper accounts
- Session account: $50 virtual starting cash; manual buys/sells, evaluate a daily signal, or enable auto scan while the browser session is connected. Dashboard updates about every five seconds; scan attempts run about every 60 seconds with cached market data and show a countdown, actual decisions and recent activity; the watchlist accepts up to 8 USD-quoted tickers. Download the session backup and trade log; the session itself can reset. Switch the toggle off to pause.
- Scheduled demonstration account: $50 virtual cash, same one-position/$10 entry/no-leverage rules, separate public `atlas-paper-state/ledger.json`. It never contains session trades or secrets. GitHub Actions is configured for 14:17 UTC daily on main, and also supports Run workflow. Runs can be delayed or disabled by GitHub; permission to push to the state branch is required. Disable the Atlas paper bot workflow to pause unattended scans. Default watchlist: SPY, QQQ, AAPL, NVDA, BTC-USD, ETH-USD; edit SYMBOLS in market_data.py to change it.
- Both use the same deterministic 50/200-day trend rule. No guaranteed profits. No leverage or shorts. One signal evaluation per symbol per completed daily bar. Data may be delayed/unavailable. Adjusted closing prices are simplified accounting references, not executable prices; no slippage, commissions or corporate actions are modeled. No automatic execution on a live account.

## Tests
Run `python -m unittest discover -v`. GitHub Actions also compiles the Python modules and runs offline engine and Streamlit smoke tests before the scheduled scan. These do not validate actual market-data availability or all deployment/UI behavior.

## BLOODHUNT DEX radar
Select BLOODHUNT in the command-center navigation. Scan pools now for research; enable the separate session toggle to simulate orders every 3 minutes while connected. The independent scheduled workflow scans every 15 minutes when GitHub permits; run or disable it under Actions. Public simulated state lives on bloodhunt-state/bloodhunt.json. Session data is separate and ephemeral. Public GeckoTerminal discovers pools across Solana, Ethereum and Base; DEX Screener cross-checks pool and token identity, price, liquidity and sell activity. Discovery is limited, not exhaustive or exclusively meme coins. The illustrative rules use $50 virtual cash, $5 entries, two positions, 0.5% assumed fee and 2% slippage per side, liquidity/volume/age/activity/momentum filters, and approximate 10% net-loss / 20% net-gain / 6-hour exit triggers. These are experimental parameters, not advice or guarantees: no contract audit, honeypot detection or actual fill model. Missing or illiquid exit quotes do not create fake proceeds; equity based on last known prices can overstate realizable value. No wallets, private keys or real orders. Scheduler timings and market data are not guaranteed.

### Live activity panel
The session panel refreshes every five seconds while open and attempts a scan approximately every three minutes when armed. The scheduled panel reads its separate public ledger every 30 seconds. Scan attempts include failures, counts, rejection reasons and actual simulated orders; the radar is decorative and animates during a request. Last-mark P&L may be stale. No forced trades or changes to strategy thresholds. GitHub Actions must be run or scheduled independently; a successful job can report a feed error in the ledger if data was unavailable.

### Crimson Winter mobile refinement
Larger winter particles, compact mobile header and watermark, collapsible simulation limitations, actual session scan telemetry and bounded recent activity feeds. The scheduled stock panel checks the public ledger every 30 seconds with a 60-second cache. No change to paper strategy or real-order capability.

## Command center / ORACLE GUI preview
ATLAS, BLOODHUNT and ORACLE use separate conditional navigation panels. Switching modules pauses the previous browser-session scanner; re-arm explicitly when returning. Existing session balances and trading histories remain separate and retained for the connected session. Independent GitHub scheduled scans are unchanged. Oracle is a design-only preview with a synthetic chart, optional static example values, disabled paper buttons and readiness checklist. No Kalshi API, credentials, model, settlement, simulated execution or real orders are implemented. Contract types are illustrative and not verified offerings. Oracle controls do not change either existing engine.

### Mobile command center
Shared responsive styles target phone widths up to 700 px, with three compact module controls, 44 px touch targets, wrapping metric cards, safe-area padding, 16 px input text and reduced chart scroll capture. At very narrow widths, ordinary columns stack. Oracle keeps its two probability cards side-by-side. Automated smoke tests check style injection and navigation; browser/device visual checks are separate.

## Read-only market data phase
Atlas optionally displays Yahoo Finance one-minute USD reference bars (60-second cache, potentially delayed; stale warning). Daily paper rules unchanged. Oracle defaults to reference data and leaves model estimates blank; labeled demo remains available. Kalshi 15-minute BTC/ETH/SOL/XRP discovery is OFF by default. Only after verifying permitted data use and private access or obtaining redistribution authorization, an operator may set the server environment variable ATLAS_KALSHI_AUTHORIZED=true (not a browser toggle). See https://docs.kalshi.com/welcome and https://kalshi.com/regulatory/agreement. Market midpoint is not a forecast. BLOODHUNT can opt into research-only refreshes without orders. Verify all providers' data-use rights before public hosting. External feeds may be delayed, blocked or rate limited.

## Oracle prediction research v1
Oracle only: an experimental 15-minute USD reference close direction model, trained on completed one-minute bars from the existing Yahoo feed. Momentum regime frequencies use a Beta(5,5) prior; chronological 70/30 validation uses non-overlapping 15-minute windows and compares Brier score with a training base-rate benchmark. The live estimate uses all available historical windows and abstains on stale/insufficient data. Optional session logging records non-overlapping forecasts per asset, resolves against exact reference close timestamps, and reports observed accuracy/Brier. It is not an official Kalshi outcome prediction, does not use a licensed settlement index, and does not trade. No real or paper settlement or P&L. Other engines unchanged.
