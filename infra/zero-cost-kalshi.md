# Atlas scheduled Kalshi research

The existing Streamlit app remains the live dashboard. The background action uses Kalshi's public read-only discovery and book routes, the existing official-terms validator, and the finalized settlement resolver. Use the **Scheduled Kalshi research** panel on Prediction History, Model Performance, or System Health for separately timestamped background state.

## GitHub settings

The action runs on standard Linux runners in the public Atlas repo. Four scheduled requests per hour can be delayed or dropped. A run skips contracts it encounters near close or after expiration. There is one prediction per eligible contract, with a separate unavailable-input record if appropriate. A scheduled job is not a continuously connected collector.

- Repository variable `ATLAS_KALSHI_AUTHORIZED=true` enables scheduled scans. A manual health probe can run independently.
- Repository variable `ATLAS_CFBENCHMARKS_AUTHORIZED=true` and Actions secrets `ATLAS_KALSHI_KEY_ID` and `ATLAS_KALSHI_PRIVATE_KEY` enable the authorized official reference WebSocket and a brief warm-up. Missing credentials allow read-only discovery but do not create an independent probability.
- Repository variable `ATLAS_KALSHI_PUBLICATION_AUTHORIZED=true` permits records to be written to `atlas-kalshi-state`. Set it only after confirming that your exchange and reference licenses allow public redistribution of the exact fields produced by this workflow, including derived factors and probabilities. The branch is public and persists Git history. If permission is absent, keep health-only mode. No secrets, order books, reference ticks, or rule text are published.
- Review access to existing GitHub Actions secrets through repository settings. Enter signing credentials there, never in Git or chat.

The state branch carries a summary, immutable prediction rows, finalized outcome rows, simulated fills and collection failures. Existing Coinbase research history stays on its original branch. The job uses ordinary Git pushes, a shared concurrency group and a fixed allowlist. A stale push fails normally. No paid integrations or SQL are used.

## Model and simulation

The independent Gaussian uses fresh official CF Benchmarks readings. Probability-model candidates use scaled logistic regression over measured inputs, including momentum, trend, volatility, mean reversion, book imbalance, target distance and time remaining. Each fit uses only earlier forecasts with outcomes finalized before issuance. Ensemble weights use paired prequential Brier errors. The market midpoint and market-informed fits are reported separately. These models and weights remain experimental, with no validated superiority assumed.

The virtual account starts at $100 and purchases at most one simulated contract per opportunity. A fill requires displayed size and positive estimated edge at the ask after a generic conservative simulated taker fee. It does not submit orders, model execution delay or estimate mark-to-market value for open contracts. The reported curve and drawdown use realized results with open positions carried at cost. Actual fees may differ by market.

Standard GitHub-hosted runners are free for public repositories under GitHub's current documentation. This workflow targets about 96 requests a day, with a four-minute cap per run. No paid runners or additional hosting are needed. Monitor actual job durations, scheduling gaps and repository state growth. Use Actions Run workflow to verify discovery; verify live prediction-to-settlement only after authorization and eligible records.
