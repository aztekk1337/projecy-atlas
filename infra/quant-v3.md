# Atlas Quant V3 research

This integration uses the supplied research core with SHA-256
`2de2ce8596aa48f842ae9bb232455242b43b1a34cf699eb9f2cfd4435d08048f`.
The production Oracle remains the champion. Quant estimates appear in Model Laboratory and use separate, versioned JSONL files. Existing forecasts, Discord receipts, and settlements retain their original IDs. Quant observations do not send production forecast alerts.

## Local deployment

Use an existing always-on Linux host with a private persistent filesystem. No paid services are required. Install the repository requirements in a Python virtual environment. Set `ATLAS_ORACLE_DATA_DIR` to a writable persistent directory outside the checkout and leave `ATLAS_ORACLE_DATABASE_URL` unset. Use one collector, one dashboard, and the same directory in both processes. Keep the Coinbase opt-in and Discord webhook in the collector's private environment. Set the Kalshi credentials and entitlement documented in the [Oracle V2 runbook](oracle-v2.md).

Run the collector with `python -m oracle_collector`. In a separate process run
`ATLAS_ORACLE_EXTERNAL_COLLECTOR=true python -m streamlit run app.py --server.address=127.0.0.1`.
Use your existing service manager to restart both processes on failure. Bind the dashboard locally or behind an existing authenticated proxy. Alternatively run `docker compose --profile collector up -d --build` with the private configuration and the existing `atlas-data` named volume. Start the worker before relying on recorded forecasts. Confirm its heartbeat in Infrastructure Health.

Enable `ATLAS_QUANT_SHADOW_AUTHORIZED=true` on the collector only after confirming permission to retain CF Benchmarks-derived observations. Independently enable `ATLAS_QUANT_BOOK_RECORDING_AUTHORIZED=true` only when retention of Kalshi quote and order-flow samples is permitted. Both default to off. The collector samples the last 90 seconds of each contract on a one-second grid. It stores source/receipt timestamps and derived fields, and omits stale, crossed or incomplete observations. Five-second trade/OFI fields describe received events only. Check available space and archive observations offline as the journals grow.

## Backup and recovery

Keep all JSONL files together, including settlement, worker, and Discord outbox/delivery journals. During a maintenance window stop both writer processes or take an atomic filesystem snapshot. For a host bind mount, copy the stopped directory to a private encrypted backup destination using a restrictive umask.

```sh
umask 077
snapshot="atlas-$(date -u +%Y%m%dT%H%M%SZ).tar"
tar -C "$ATLAS_ORACLE_DATA_DIR" -cf "$snapshot" .
sha256sum "$snapshot" > "$snapshot.sha256"
tar -tf "$snapshot"
```

Restart the services after copying. Verify the checksum and restore into an empty private staging directory first. Confirm predictions and resolutions in the dashboard and keep the matching Discord receipts so previously sent events stay deduplicated. Never copy secret files into the data directory. Archive files are private and should not be committed or sent to Discord.

## Models and evaluation

| Model | Method and inputs | Cost and validation |
|---|---|---|
| Conditional Gaussian | Arithmetic Brownian index conditional on the latest authorized point. For future grid times \(t_i\), covariance is \(\sigma^2\min(t_i,t_j)\). Completed official window sum is fixed. Apply the contract's half-quantum boundary under continuous rounding. Differentiate the tail probability for spot sensitivity. | Linear grid work, at most 60 scheduled readings. Aligned final-minute samples and authorized CF history are required. |
| EWMA | Update squared dollar increments with half-life weighting, using contiguous one-second observations. | Linear in lookback. Reject zero measured variance. |
| Gaussian, Student-t, and jump Monte Carlo | Weight independent increments by their contribution to future readings. Student-t is variance normalized. The jump candidate adds zero-mean compound Poisson increments. | Paths × seconds, processed in batches. Tail parameters need independent fitting. Simulation error is separate from model uncertainty. |
| Historical block bootstrap | Draw contiguous blocks of past increments and apply the same remaining-reading weights. | Paths × seconds. Requires licensed, sequence-aligned history available before issuance. |
| GARCH and HAR-RV | GARCH updates conditional variance with the previous squared increment and variance. HAR uses daily, weekly and monthly averaged realized variance features. | Linear variance filter and bounded lag means. Fitting and forecast scoring are independent research tasks. |
| Kalman, Bayesian and regime candidates | Causal scalar Kalman update. Bayesian prior odds multiplied by an independently estimated likelihood ratio. Volatility bins use frozen training terciles. | Linear Kalman passes and constant-time updates. Parameters and cutoffs require a predeclared training window. |
| Midpoint forecast | Ridge and fixed gradient boosting use timestamped midpoint, spread, midpoint-to-champion gap, imbalance and contract time remaining. Labels are exact later same-ticker samples for 1, 5, 10, 30 and 60 seconds. | One selected pair per contract/horizon. Train-only scaling for ridge and purge training labels unavailable at the holdout boundary. Compare MAE/RMSE against no change. |

Before collecting validation data, record the cutoff and research protocol privately. For example:

```sh
python -m oracle_quant_evaluation "$ATLAS_ORACLE_DATA_DIR" BTC --holdout-start 2027-01-01T00:00:00Z
```

The settlement evaluator compares paired checkpoints against the existing Oracle, Kalshi midpoint, and an earlier finalized historical base rate. It reports Brier score, log loss, accuracy, calibration, observed conditional interval coverage, abstentions and an approximate paired block-bootstrap Brier interval. The midpoint evaluator reports fixed ridge and boosting baselines and a challenger selected on three purged inner windows. Its interval comes from inner residuals and is checked against the independent later window. Reports with insufficient samples are expected before collection. The CLI does not promote models. No authorized holdout dataset or verified predictive advantage ships with this release.

The adapter intentionally rejects nonaligned index times, missing official partial-window tick counts, stale data, and unavailable source arrivals. Official contract settlement is resolved by Atlas's existing finalized-market path. Use [Kalshi's CF feed specification](https://docs.kalshi.com/websockets/cfbenchmarks-value) and [order book specification](https://docs.kalshi.com/websockets/orderbook-updates) before interpreting coverage. The order-flow measure follows [Cont, Kukanov & Stoikov](https://arxiv.org/abs/1011.6402). The queue-weighted price is a feature and should not be treated as the fitted [Stoikov microprice](https://doi.org/10.1080/14697688.2018.1489139). See [Corsi's HAR-RV paper](https://doi.org/10.1093/jjfinec/nbp001) and [Gneiting & Raftery on proper scoring rules](https://doi.org/10.1198/016214506000001437).

Work still needed before any promotion includes independently captured CF and book history, a sealed licensed-data holdout, fitted GARCH/HAR calibration, data on cross-exchange features and lead/lag, interval coverage by regime, and production latency measurements. No estimate is an executable order price.

## Local compute measurement

A synthetic 300-second calculation on the development host measured 0.0076 ms median,
0.0088 ms P95 and 0.3429 ms max for Gaussian (4,000 calls). The 4,096-path Gaussian
simulation measured 25.01 ms median, 79.01 ms P95 and 120.63 ms max (30 calls).
The benchmark process peaked at 40,656 KiB RSS. These are isolated compute
measurements. End-to-end ingestion, disk-write, and dashboard latency remain
unmeasured in production.
