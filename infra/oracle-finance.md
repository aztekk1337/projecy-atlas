# Kalshi Finance 15m scanner

In the existing Atlas production menu, choose **Oracle view → Finance 15m**. Atlas reads Kalshi's Financials catalog and includes production-shaped series listed at the `fifteen_min` frequency. It groups FX, Treasury yields, and indexes/other financials. An individual contract must actually be open and span exactly 15 minutes.

The selected series refreshes about every 15 seconds using shared cached REST snapshots and a retry window after rate limits. The view labels retrieval time, hides stale prices, and doesn't present expired contracts as active. Open **Recent official results** to fetch up to twelve finalized outcomes for the selected series.

This feature uses the existing `ATLAS_KALSHI_AUTHORIZED` server setting. It adds no credentials or subscriptions. Kalshi's current midpoint is a market quote, not an Atlas finance prediction. FX and Treasury contracts can use different Pyth closing observations, and some index contracts specify a priority list of agencies. Atlas leaves the finance forecast unavailable until authorized point-in-time data and that series' exact settlement rules can be validated. Finance markets remain separate from the existing crypto collectors, forecasts, and performance logs.

Development verification found 29 listed series and two-sided active EUR/USD, USD/JPY and 10-year Treasury quotes at the sampled time. The S&P 500 series returned no active contract in that check. Separately, the official-results endpoint and verification gates returned 12 eligible outcomes each for EUR/USD, USD/JPY, 10-year Treasury and S&P 500.

## Multi-market navigation and monitoring

The left sidebar selects **Crypto** or **Finance**. Crypto is the default. The selected category, rail mode, and crypto/finance asset selection are kept in URL query parameters for reloads and category switches. The native sidebar can also be opened or closed on small screens. The former Finance 15m menu option remains a shortcut.

Crypto's original four validated-series adapters, forecast controls and collectors remain on the Crypto route. The Market Scanner's additional series section can discover further catalog-listed 15-minute crypto markets. These are quote-only until their settlement mapping is independently verified. Finance uses its own methodology display, held-out status, official results and observed market quotes. The quote timeline contains only observed REST midpoints for the current ticker in this session. The order-book view labels its top quote sizes as Kalshi contract counts. It provides no underlying volume or reference substitute. When Kalshi has no current contract, Atlas reports that fact without inferring a market holiday or fabricating hours.

For independent health monitoring on the existing private collector, enable `ATLAS_FINANCE_MONITOR=true` and set `ATLAS_FINANCE_MONITOR_SERIES` to a comma-separated list of at most four official Financials catalog series IDs. The normal `ATLAS_KALSHI_AUTHORIZED=true` and a persistent data directory are also required. The worker makes bounded requests once a minute, respects rate-limit retry windows and atomically writes only market availability and scan timestamps to `finance-monitor.json`. Dashboard navigation does not start or stop it. A dashboard on another host needs access to the same private file to show those checks.

Separate finance forecasting and accuracy remain unavailable pending an authorized official reference feed and independent validation per settlement method. This release does not publish finance prediction alerts or aggregate scan observations with crypto prediction accuracy.
