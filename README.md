# ATLAS LIVE — Crimson Protocol

**Oracle is the Kalshi production dashboard.** It opens directly to the active 15-minute contract probability view. Exchange credentials are used for read-only market data. Coinbase direction research remains in the legacy dashboard.

## Run
Python 3.11+, then `python -m pip install -r requirements.txt` and `python -m streamlit run app.py`. Streamlit Community Cloud uses main / app.py after merge.

## FOMO Radar (paper only)
Open **Markets → FOMO Radar** in the sidebar, choose it in the Oracle view menu, or append `?atlas_market=fomo`. Not a FOMO app connection. No wallets, signing, real orders or Oracle forecast changes.

- **Background** (default): the first visit to FOMO starts one paper worker per running Streamlit process. It keeps scanning, simulating entries and checking exits after all tabs close. Anyone can view this shared simulation; visitors cannot change its controls. It starts separately from all previous tab accounts. If Streamlit sleeps, restarts or loses connectivity, checks can be missed. Reopen FOMO to resume from the latest saved scan. There is no replay of missed prices.
- **This tab**: separate, session-only account. Entries start off. **Auto paper snipe** enables simulated entries on subsequent scans. Leaving this view pauses tab checks and disarms tab entries. A lost session clears only the tab account.
- Atlas checks about once a minute. It samples the first GeckoTerminal pages for new, trending and PumpSwap pools on Solana. Up to 30 young pools are revisited by liquidity. Only Pump venues or mints ending in `pump` are considered for paper entries. This is a heuristic, not complete memecoin coverage, wallet tracking or launch-block sniping. Public responses may be delayed. Freshness checks use fetch time, not the time of the last on-chain trade.
- A pool needs 10 minutes of history, $50k liquidity and $10k trailing hourly volume. Last five minutes: at least $2.5k volume, 2–25% price rise, 10 buys, 3 sells, 60% buys by count and 2× the prior dollar volume rate. The baseline removes the last five minutes from the trailing hour and adjusts for younger pools. No positive baseline means no signal.
- DEX Screener checks up to four distinct candidates per scan, highest burst first, plus open positions even during discovery outages. Entries require matching chain, pair and base mint, a price within 10%, $50k depth, 10 hourly sells, recent sells and a positive five-minute move of at most 25%. These checks cannot rule out scams, wash trading or unsellable tokens.
- $50 simulated cash per account, $5 per mint once per account, two concurrent positions. BLOODHUNT applies 0.5% fee and 2% slippage per side. Exits are evaluated at sampled prices (−10%, +20%, or six hours); missing or impaired quotes never generate proceeds. Turning off entries keeps exit checks running.

### FOMO horizon learner (optional, paper only)

Under **FOMO Radar → This tab**, turn on **Learn short vs. longer holds**. Leave
auto entries off to gather comparisons without opening paper-account positions.
The learner watches up to four matched candidates and uses each candidate's
same entry and later quote path for baseline (6h), quick (20m), and longer
(up to 24h) exits. Each applies the same assumed costs and hard loss rule. The
longer rule can trail a gain. These are sampled-price simulations, not
executable fills, promises of returns, or token safety checks.

A rule can change new simulated entries only after it beats the baseline after
costs in both earlier matched examples and a later holdout. Overlapping training
outcomes are purged. Two pool cohorts learn separately; low evidence keeps the
baseline. The learner can skip entries if all three rules lost in both samples.
Comparisons with insufficient valid marks are excluded and counted separately;
excessive gaps block promotion. Gaps can bias the completed sample, especially if pools lose liquidity. Keep
the result experimental until coverage and quote-gap rates are understood.
Open positions retain their selected rule, and risk/position size never grow
automatically. This does not connect to fomo.family or use a wallet.

Background learning is off by default. A host operator can enable it with
`ATLAS_FOMO_ADAPTIVE=true` alongside the existing entry toggle. Learning state
uses the existing FOMO checkpoint, not Prisma unless explicitly configured.
Free Streamlit can sleep or restart; a browser session and its evidence can be
lost, and long comparisons can expire without a score.

### FOMO worker settings (server only)
Set environment variables or Streamlit Secrets and restart the affected process. Never commit connection strings. `ATLAS_FOMO_MODE` defaults to `embedded`. Set it to `off` for tab-only operation or `external` for a read-only dashboard backed by a separate worker. Set `ATLAS_FOMO_AUTO=false` on the worker host to stop new entries without stopping scans or exit checks. Stopping an external worker requires stopping its process.

The checkpoint stores the current balance, positions, previously tested mints, scan counter, latest results, 30 scans and up to 100 recent fills (last 50 displayed). New local accounts use an atomic, SQL-free `fomo.json` under `ATLAS_FOMO_DATA_DIR`, then `ATLAS_ORACLE_DATA_DIR`, then `~/.atlas`. Already-existing SQLite accounts remain on `fomo.sqlite3` until migrated with all writers stopped: `python -m atlas_fomo_worker --migrate-sqlite /path/to/data --writers-stopped`. That keeps the source and copies the current revision, paper balance, positions and learner state; it does not overwrite a JSON account. Explicit `ATLAS_FOMO_STORAGE=json` refuses to start over when a legacy local account exists. The disk must be persistent for recovery across host replacement; Streamlit Cloud local files can disappear.

PostgreSQL is opt-in via `ATLAS_FOMO_DATABASE_URL` only. FOMO no longer inherits `ATLAS_ORACLE_DATABASE_URL`. To resume a prior PostgreSQL FOMO account, explicitly configure the same database for FOMO. Stores never merge or automatically switch on failure. The worker creates a separate `atlas_fomo_checkpoint` table unless `ATLAS_ORACLE_MANAGED_SCHEMA=true`. In that case, run `python -m atlas_fomo_worker --init-db` with a schema owner first and grant the worker SELECT/INSERT/UPDATE and the dashboard reader SELECT.

To continue independently of Streamlit, run `python -m atlas_fomo_worker` under a process supervisor on an always-on host. Point both processes at the same PostgreSQL database (or same local volume on a single host) and use `ATLAS_FOMO_MODE=external` on the dashboard. For Compose: `ATLAS_FOMO_MODE=external docker compose --profile fomo up -d --build dashboard fomo-worker`. Persist that mode in the Compose environment for subsequent restarts. The worker has no HTTP port. Overlapping scans cannot both commit the same revision. Verify the counter increases with all tabs closed. The monitor flags missed updates after two scan intervals.

## Legacy paper dashboard
Run `python -m streamlit run legacy_dashboard.py` to access the original Atlas and BLOODHUNT paper tools.

### Two separate paper accounts
- Session account: $50 virtual starting cash; manual buys/sells, evaluate a daily signal, or enable auto scan while the browser session is connected. Dashboard updates about every five seconds; scan attempts run about every 60 seconds with cached market data and show a countdown, actual decisions and recent activity; the watchlist accepts up to 8 USD-quoted tickers. Download the session backup and trade log; the session itself can reset. Switch the toggle off to pause.
- Scheduled demonstration account: $50 virtual cash, same one-position/$10 entry/no-leverage rules, separate public `atlas-paper-state/ledger.json`. It never contains session trades or secrets. The legacy GitHub Actions workflow supports manual runs. Permission to push to the state branch is required. Default watchlist: SPY, QQQ, AAPL, NVDA, BTC-USD, ETH-USD; edit SYMBOLS in market_data.py to change it.
- Both use the same deterministic 50/200-day trend rule. No guaranteed profits. No leverage or shorts. One signal evaluation per symbol per completed daily bar. Data may be delayed/unavailable. Adjusted closing prices are simplified accounting references, not executable prices; no slippage, commissions or corporate actions are modeled. No automatic execution on a live account.

## Tests
Run `python -m unittest discover -v`. GitHub Actions also compiles the Python modules and runs offline engine and Streamlit smoke tests on pull requests and before a manual legacy scan. These do not validate actual market-data availability or all deployment/UI behavior.

## BLOODHUNT DEX radar
Select BLOODHUNT in the command-center navigation. Scan pools now for research; enable the separate session toggle to simulate orders every 3 minutes while connected. The legacy workflow can be run manually under Actions. Public simulated state lives on bloodhunt-state/bloodhunt.json. Session data is separate and ephemeral. Public GeckoTerminal discovers pools across Solana, Ethereum and Base; DEX Screener cross-checks pool and token identity, price, liquidity and sell activity. Discovery is limited, not exhaustive or exclusively meme coins. The illustrative rules use $50 virtual cash, $5 entries, two positions, 0.5% assumed fee and 2% slippage per side, liquidity/volume/age/activity/momentum filters, and approximate 10% net-loss / 20% net-gain / 6-hour exit triggers. These are experimental parameters, not advice or guarantees: no contract audit, honeypot detection or actual fill model. Missing or illiquid exit quotes do not create fake proceeds; equity based on last known prices can overstate realizable value. No wallets, private keys or real orders. Scheduler timings and market data are not guaranteed.

### Live activity panel
The session panel refreshes every five seconds while open and attempts a scan approximately every three minutes when armed. The scheduled panel reads its separate public ledger every 30 seconds. Scan attempts include failures, counts, rejection reasons and actual simulated orders; the radar is decorative and animates during a request. Last-mark P&L may be stale. No forced trades or changes to strategy thresholds. The legacy GitHub Actions workflow is manual. a successful job can report a feed error in the ledger if data was unavailable.

### Crimson Winter mobile refinement
Larger winter particles, compact mobile header and watermark, collapsible simulation limitations, actual session scan telemetry and bounded recent activity feeds. The scheduled stock panel checks the public ledger every 30 seconds with a 60-second cache. No change to paper strategy or real-order capability.

## Legacy command center
ATLAS, BLOODHUNT and ORACLE use separate conditional navigation panels. Switching modules pauses the previous browser-session scanner; re-arm explicitly when returning. Existing session balances and trading histories remain separate and retained for the connected session. Legacy workflow runs are manual. Oracle also offers a labeled demo with synthetic values.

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

The dashboard labels disconnected, delayed and stale quotes separately. Exchange-to-server latency uses source timestamps. Trade-to-chart latency also uses the browser clock, so clock skew affects it. Once-per-second rendering is a target while the page is active. In the legacy dashboard, BLOODHUNT uses the selected asset’s Coinbase reference context and keeps its own DEX feed and session state.

## Hosting

Streamlit Community Cloud can render the dashboard while awake. It is unsuitable as the sole collector because the app can sleep or restart. Run `python -m oracle_collector` on an always-on host. Use PostgreSQL when the dashboard and worker run on separate hosts, or share a local persistent JSONL volume when they run together. Set `ATLAS_ORACLE_EXTERNAL_COLLECTOR=true` on Streamlit when a separate collector is active. The frontend still records a prediction before displaying it when needed. Deployments with multiple frontend replicas open one market WebSocket per process.

To host both services on a persistent machine, supply the variables above through the host's secret manager and run `docker compose --profile collector up --build -d`. Compose binds the dashboard to localhost port 8501 for access through a TLS reverse proxy and restarts the independent collector when needed. The database is external to both containers. The collector needs only the Coinbase authorization flag and the database URL. Omit the collector profile to run the dashboard without PostgreSQL. Keep production credentials out of Git and the image.

See [Phase 2 production activation](infra/production.md) for managed PostgreSQL roles, hosting, Kalshi secrets, automated backup and restore, and production latency measurement.

For persistent JSONL forecasts and Discord alerts without PostgreSQL, see the [ATLAS DISCORD setup guide](infra/discord.md).

## Confirmed BTC calls (experimental)

Oracle's BTC live panel shows a separate, immutable paper-only confirmation call. A collector observes the market for at least one minute, then scans until five minutes remain. Both the Gaussian and Student-t estimates must favor the same side with at least 65% estimated probability; recent index momentum must agree, fresh Kalshi quotes must have a spread no wider than 10¢, and estimated edge must exceed 3¢ per contract after an illustrative general taker fee (multiplier 1, rounded up for one contract). Fresh opposing observed trade flow vetoes the call; unavailable trade flow is not invented. The rule must persist for at least 10 seconds on distinct reference observations without a gap above 3 seconds. These are research settings, not calibrated confidence or a validated trading strategy. No call is forced and no order is placed. The five-minute pick remains independent.

The confirmed worker runs with the existing collector and persistent JSONL path. The history bridge must be upgraded and the collector restarted to expose the new journal to remote Streamlit deployments. History records official finalized Kalshi results and illustrative one-contract P&L, assuming the recorded ask was filled and the estimated fee applies. Actual fees may vary by market and fills are not guaranteed. See https://kalshi.com/fee-schedule. No retrospective calls are generated. During downtime the collector may miss windows; a missing call is not a loss or proof of intentional abstention.

Optional Discord delivery uses the existing authorized webhook and durable outbox. Set `ATLAS_CONFIRMED_DISCORD_AUTHORIZED=true` on the collector to opt in. Expired calls are not queued as new alerts.

### Unified Oracle terminal

The production live screen places the verified reference chart, current index and strike, market countdown, confirmed BTC call, experimental YES/NO estimate, fresh bid/ask quotes, observed volume, reversal state and recent settled calls in one responsive terminal. The confirmed call is independent of the changing live estimate; remote records may lag the collector by approximately 30 seconds. Stale or unverified quotes are blank rather than presented as current. Price and quote feeds, model details, and research settings remain independent; expanded analysis panels stay below the terminal. The chart still supports range selection, line/10-second candles, and fullscreen.

### Oracle decision diagnostics and late scalp research

On BTC **Prediction History**, decision diagnostics aggregate the actual strict confirmation loop's primary reason per minute, including missing verified contracts and storage/collector failures. Writes run off the confirmation thread; a bounded queue may drop minutes during outages and the last partial minute can be lost during a restart. Older no-trade rows have no reconstructed explanations.

The separate **Late scalp v1** research ledger defaults on while the existing authorized BTC collector runs (disable with `ATLAS_ORACLE_SCALP_ENABLED=false`). It uses one simulated contract per observed window, immutable entries and exits in the configured archive, and official settlement when no fresh early exit succeeded. It does not use the browser's simulated wallet, place real orders or guarantee continuous uptime. The trailing high-water mark is in process memory and resets on restart. The strict rules are unchanged. Compare estimated fee-inclusive results and export each strategy's history; not an equal-window backtest or live fill verification.

### PostgreSQL free-tier recovery

When Prisma reports `planLimitReached`, it blocks database operations for the workspace. Oracle shows a storage error rather than inventing history, and waits five minutes between retries within each app process. The live market chart can still run from its feed. The provider's normal monthly reset or the one-time 24-hour restore (if available in Prisma Console) controls when access returns. Deploy the lower-usage code before using any restore window, and back up the ledger first. Outage windows can be missing; do not reconstruct forecasts as if they had been issued live.

On PostgreSQL the contract collector stores at most one optional raw training sample per observed contract, rotating the sampled checkpoint. The forecast/checkpoint decisions and on-time write deadlines are unchanged; training has fewer fresh examples and may abstain where validation is thin. Settlement discovery includes saved forecast-only contracts even when no raw sample was retained. The chart still refreshes every second; saved archive panels refresh less often and may lag. Confirmed calls and official outcomes stay in the existing database without a migration. Actual usage varies with enabled research, assets and app/worker replicas. Leave high-rate optional order-book recording off on small plans and check the workspace's daily operation usage after recovery.

For a private, same-host SQL-free deployment and a tested PostgreSQL-to-JSONL
migration path, see [Atlas continuity and research gates](infra/oracle-continuity.md).
