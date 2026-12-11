# Kalshi Finance 15m scanner

In the existing Atlas production menu, choose **Oracle view → Finance 15m**. Atlas reads Kalshi's Financials catalog and includes production-shaped series listed at the `fifteen_min` frequency. It groups FX, Treasury yields, and indexes/other financials. An individual contract must actually be open and span exactly 15 minutes.

The selected series refreshes about every 15 seconds using shared cached REST snapshots and a retry window after rate limits. The view labels retrieval time, hides stale prices, and doesn't present expired contracts as active. Open **Recent official results** to fetch up to twelve finalized outcomes for the selected series.

This feature uses the existing `ATLAS_KALSHI_AUTHORIZED` server setting. It adds no credentials or subscriptions. Kalshi's current midpoint is a market quote, not an Atlas finance prediction. FX and Treasury contracts can use different Pyth closing observations, and some index contracts specify a priority list of agencies. Atlas leaves the finance forecast unavailable until authorized point-in-time data and that series' exact settlement rules can be validated. Finance markets remain separate from the existing crypto collectors, forecasts, and performance logs.

Development verification found 29 listed series and two-sided active EUR/USD, USD/JPY and 10-year Treasury quotes at the sampled time. The S&P 500 series returned no active contract in that check. Separately, the official-results endpoint and verification gates returned 12 eligible outcomes each for EUR/USD, USD/JPY, 10-year Treasury and S&P 500.
