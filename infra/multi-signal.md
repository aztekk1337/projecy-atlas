# Oracle multi-signal settlement research

The live conditional Gaussian and Monte Carlo forecasts still run on the authorized CF Benchmarks index, and the existing validated Oracle remains the champion. The collector can retain a versioned multi-signal sample with a research checkpoint. Old records are never enriched retroactively.

The sample combines Gaussian and Student-t estimates, index distance and momentum, measured volatility, the official window's progress and required remaining average, and the contemporaneous Kalshi book. Book features include the spread, top-queue weighted midpoint, five-level imbalance and depth, plus recent order flow and trades when available. Missing flow is represented explicitly with availability indicators. An unavailable, stale, late or wrong-contract book does not produce a multi-signal sample.

With the existing authorized market-data setup, enable `ATLAS_QUANT_SHADOW_AUTHORIZED=true` on the collector and use a persistent `ATLAS_ORACLE_DATA_DIR`. No database service is required. `ATLAS_QUANT_BOOK_RECORDING_AUTHORIZED` separately controls the continuous quote-research journal. Keep data and backups private and verify redistribution rights before enabling any research publication.

Choose and document the UTC holdout date before inspecting scores. Run the existing evaluation command on the collector volume, once per asset.

```sh
python -m oracle_quant_evaluation /private/atlas/data BTC --holdout-start 2027-01-01T00:00:00Z
```

Replace the example cutoff with your predeclared cutoff. Each asset and checkpoint is evaluated separately. Pre-cutoff labels must already have finalized, and the holdout begins at the specified cutoff. Fixed logistic regression and gradient boosting models and their equal-weight ensemble are scored on paired contracts. Reports include Brier score, log loss, reliability bins and block-bootstrap uncertainty. The champion comparison uses only rows with a contemporaneous champion forecast. Insufficient samples produce an explicit status. The default minimum is 150 training and 100 holdout contracts per asset and checkpoint.

The ensemble has no calibration or promotion gate for production and is offline only. Exchange lead-lag research needs synchronized, authorized historical observations from additional exchanges. Fixture results do not establish real-market accuracy.
