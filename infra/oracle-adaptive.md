# Oracle Adaptive Intelligence Test Lab

## Audit

- **Displayed experimental settlement probability.** `oracle_quant_adapter.live_forecast` validates the official contract, fresh CF Benchmarks receipts and the official partial window. `oracle_quant_math.timed_settlement` uses target precision, observed settlement sum, reference level, elapsed time and measured EWMA variance. Those inputs determine the main Gaussian YES probability; NO is its complement. A fixed presentation threshold determines the displayed call. The existing Student-t and Gaussian Monte Carlo estimates are shown as separate simulations.
- **Validated contract model.** `oracle_contract_model` uses contract time, index-to-strike distance, reference volatility and momentum, Kalshi volume and partial-window distance. Its existing chronological eligibility rules and checkpoint model remain in place.
- **Measurements and shadow models.** Prime chart structure, RSI divergence, factor registry, order flow, index and quote divergence, and Reversal Radar warnings do not modify the main probability. Multi-signal and Prime consensus weighting and calibration run offline. The scheduled research ensemble is separate.
- **Other models.** Kalman, Bayesian update, GARCH, HAR-RV, Student-t and jump-diffusion Monte Carlo, and block bootstrap remain in the existing Quant research code. Their availability as mathematical functions does not make them fitted live probability models. Quote prediction targets and Coinbase direction outcomes are separate. Some Nexus sources and liquidity/quote history still lack verified aligned archives.

## Synthetic benchmark

Run from the Atlas checkout as an offline operator:

```sh
python -m oracle_adaptive_stress --per-scenario 7200 --seed 2217 --output /tmp/atlas-stress.json
```

This command uses one numerical worker, batches paths in groups of 512, and limits each scenario to 20,000 paths. The public dashboard only reads a precomputed aggregate. The bundled report uses 100,800 settlement paths across 14 scenarios plus a separate 1,680-path reversal stress population. The first 30% of each synthetic scenario fits the base rate and regime-specific nonnegative joint-error weights; later independent paths are scored separately. Regimes use a predeclared threshold on trailing return normalized by measured volatility. The liquidity case uses a price-impact proxy. Conflicting signals are opposing moves over different windows. Missing or stale observations are simulated via explicit abstentions. No generated book, quote or exchange label is treated as actual market data.

The settlement benchmark uses the exact final-minute sample grid, precision boundary, production volatility initialization, Gaussian and both independent Monte Carlo methods, plus target, momentum and base-rate baselines. A parity test compares synthetic adapters with live formulas at four checkpoints. It cannot benchmark models that require licensed order flow, market probability, a fitted champion, or real cross-exchange observations. The reversal stress selects 1, 2, 4 or 6 observation confirmation on a development subset against a separate ten-observation sustained event. It reports contract-level precision/recall and timing on untouched paths. This is separate from the existing calibrated six-horizon real-data evaluator.

## Official historical results

Eight finalized Kalshi labels were verified through the existing public resolver during development. They had no matching licensed point-in-time prediction observations in the evaluation environment. Real accuracy remains unmeasured. Use `oracle_contract_backfill` when you have licensed historical source and arrival timestamps. For existing collector recordings, choose a UTC holdout boundary before inspecting scores:

```sh
python -m oracle_adaptive_report /private/atlas/data BTC --holdout-start 2027-01-01T00:00:00Z --output /private/atlas/reports/BTC.json
```

Repeat per asset. Point `ATLAS_ORACLE_ADAPTIVE_REPORT_DIR` at a server-local directory containing release-approved aggregate reports. Keep source archives private. The report combines existing settlement/model comparisons, paired block-bootstrap benchmarking, and reversal evaluation. No real rows were added to public state.

New eligible checkpoints can record normalized distance, the conditional reference shock needed to reach 45% or 55%, and a 30-second fixed-level Brownian touch probability in the original immutable JSONL event. A touch is not settlement and is never exposed as a forecast of the next price flip. The shock calculation holds measured volatility, time and already observed settlement samples constant.

Hidden Markov and Bayesian breakpoint models, independently fitted jump/regime simulations, and validated cross-exchange reversal features are outstanding. No synthetic result promotes a model or changes the displayed probability.
