# ATLAS LIVE — Crimson Protocol

**Oracle Scanner is the production dashboard.** It opens directly to the active Kalshi contract forecast, with Coinbase direction research available inside Oracle. Exchange credentials are used for read-only market data.

## Run
Python 3.11+, then `python -m pip install -r requirements.txt` and `python -m streamlit run app.py`. Streamlit Community Cloud uses main / app.py after merge.

## Legacy paper dashboard
Run `python -m streamlit run legacy_dashboard.py` to access the original Atlas and BLOODHUNT paper tools.

### Two separate paper accounts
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

## Command center
ATLAS, BLOODHUNT and ORACLE use separate conditional navigation panels. Switching modules pauses the previous browser-session scanner; re-arm explicitly when returning. Existing session balances and trading histories remain separate and retained for the connected session. Independent GitHub scheduled scans continue on their existing schedules. Oracle also offers a labeled demo with synthetic values.

### Mobile command center
Shared responsive styles target phone widths up to 700 px, with three compact module controls, 44 px touch targets, wrapping metric cards, safe-area padding, 16 px input text and reduced chart scroll capture. At very narrow widths, ordinary columns stack. Oracle and Kalshi sit side by side in compact cards. Automated smoke tests check style injection and navigation; browser/device visual checks are separate.

See [Oracle V2 contract mode](infra/oracle-v2.md) for settlement alignment, historical validation, and Discord deployment.
See [Quant V3 research](infra/quant-v3.md) for opt-in collection, local JSONL deployment, and holdout evaluation.
See [Kalshi-first production activation](infra/production-activation.md) for entitlement checks and persistent local recording.
See [Dedicated Oracle verification and audit](infra/dedicated-oracle.md) for production checks, Discord diagnostics, and the accuracy export.

## Oracle crypto research

Oracle uses Coinbase Exchange public 1-minute USD candles for BTC, ETH, SOL and XRP. TradingView Lightweight Charts renders those same candles and places the live 15-minute direction probability on the candle whose close seeded the forecast. Exchange timestamps are UTC. One Coinbase WebSocket per app process receives ticker, trades, Level 2 batch and heartbeat messages. The display samples it once per second. TradingView updates the existing price line, completed candles and prediction markers in place. Oracle still issues only after a completed candle is published. The model has no validated intrabar path. The pinned chart library is served by Streamlit with the app.

The Coinbase feed defaults to disabled. After confirming that [Coinbase market-data terms](https://www.coinbase.com/legal/market_data) permit the intended use and deployment audience, set `ATLAS_COINBASE_AUTHORIZED = "true"` in Streamlit Secrets or `ATLAS_COINBASE_AUTHORIZED=true` in the server environment. Public candles require no API key. The app shares a cache per process and retries automatically with bounded backoff, honoring Coinbase rate-limit instructions. During a feed interruption the chart retains the last available candles and Oracle pauses new forecasts.

Oracle chooses among the historical base rate, the previous momentum-regime method and two regularized logistic models using chronological validation. The later walk-forward backtest compares Brier score and directional accuracy on non-overlapping 15-minute outcomes. Each fit uses outcomes resolved by the forecast timestamp. Export the backtest observations and recorded live forecasts as CSV. Predictive performance can vary by asset and period. Oracle forecasts the direction of the Coinbase reference close and uses exact-time reference prices to resolve logged observations.

### Oracle Performance & Prediction Log

Choose **Performance & prediction log** in Oracle and select BTC, ETH, SOL or XRP. The ledger tracks every issued forecast once per asset and target window, with its model version, confidence, reference close and forecast price. Correct and incorrect outcomes use the exact completed Coinbase target candle. Pending forecasts remain unscored. When an exact target candle is still unavailable after five minutes and a healthy feed has returned, the outcome is marked unverifiable.

Daily, weekly and monthly windows are trailing 24-hour, 7-day and 30-day periods in UTC, alongside lifetime statistics. The module reports directional accuracy, Brier score, USD mean absolute and root mean squared price errors, calibration and rolling results. Baselines use no change and the historical up frequency paired with the last observed price. The Oracle price estimate uses the median realized 15-minute return of previously resolved comparable windows. Model-version comparisons are observational. Live statistics exclude historical backtests. The history supports filters, search and CSV export, and TradingView shows forecast markers on candles available in the shared two-day chart history.

For durable prediction records, configure `ATLAS_ORACLE_DATABASE_URL` with persistent PostgreSQL 14+ in Streamlit Secrets or the server environment. For a local authoritative ledger without PostgreSQL, set `ATLAS_ORACLE_DATA_DIR` to a persistent filesystem and leave the database URL unset. Leave both settings unset to display unrecorded live forecasts and Kalshi quotes. When using PostgreSQL, supply a dedicated database, initialize its schema with the owner role, and configure TLS for remote connections. Keep the configured ledger across restarts and redeployments. Oracle pauses issuance if it cannot record the prediction before its target time. Forecasts and their outcomes are append-only and deduplicated. The ledger also records feed failures and model abstentions.

With the database and authorized Coinbase feed configured, opening Oracle starts a collector for all four assets while that Streamlit process is running. For continuous collection while Streamlit sleeps or redeploys, run `python -m oracle_collector` in an always-on service with the same database URL and `ATLAS_COINBASE_AUTHORIZED=true`. Concurrent collectors reuse the first recorded prediction for each window. A collector outage can leave gaps in issuance. Historical windows are never inserted retroactively as live forecasts.

### Authenticated Kalshi stream

Set `ATLAS_KALSHI_AUTHORIZED="true"`, `ATLAS_KALSHI_KEY_ID` and `ATLAS_KALSHI_PRIVATE_KEY` in Streamlit Secrets or the server secret store. Use market-data-only permissions wherever the exchange account supports them. The private key is used server-side with Kalshi's [official WebSocket authentication](https://docs.kalshi.com/getting_started/quick_start_websockets). The app subscribes only to ticker, trade, order-book and market lifecycle channels. It discovers the nearest active 15-minute contract per asset, switches on expiry or lifecycle change, and requests a fresh book after reconnects or sequence gaps. Ask quotes are calculated as the complement of the opposite bid. Kalshi quotes reflect the contract and its settlement rules. Oracle forecasts Coinbase reference-price direction.

The dashboard labels disconnected, delayed and stale quotes separately. Exchange-to-server latency uses source timestamps. Trade-to-chart latency also uses the browser clock, so clock skew affects it. Once-per-second rendering is a target while the page is active. BLOODHUNT shares the selected asset’s Coinbase reference context but keeps its own DEX feed, positions and scan schedule.

## Hosting

Streamlit Community Cloud can render the dashboard while awake. It is unsuitable as the sole collector because the app can sleep or restart. Run `python -m oracle_collector` on an always-on host. Use PostgreSQL when the dashboard and worker run on separate hosts, or share a local persistent JSONL volume when they run together. Set `ATLAS_ORACLE_EXTERNAL_COLLECTOR=true` on Streamlit when a separate collector is active. The frontend still records a prediction before displaying it when needed. Deployments with multiple frontend replicas open one market WebSocket per process.

To host both services on a persistent machine, supply the variables above through the host's secret manager and run `docker compose --profile collector up --build -d`. Compose binds the dashboard to localhost port 8501 for access through a TLS reverse proxy and restarts the independent collector when needed. The database is external to both containers. The collector needs only the Coinbase authorization flag and the database URL. Omit the collector profile to run the dashboard without PostgreSQL. Keep production credentials out of Git and the image.

See [Phase 2 production activation](infra/production.md) for managed PostgreSQL roles, hosting, Kalshi secrets, automated backup and restore, and production latency measurement.

For persistent JSONL forecasts and Discord alerts without PostgreSQL, see the [ATLAS DISCORD setup guide](infra/discord.md).
