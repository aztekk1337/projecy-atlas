# Oracle Apex

Apex is additive. The existing live Gaussian and validated-ML interfaces, optional Cortex and Leviathan panels, reference watchdog, TradingView, JSONL, Discord and mobile layout continue to operate. The Apex panel can be hidden with `ATLAS_APEX_PANEL=false`. Hiding it does not change collection or forecasts.

## Evidence and forecast participation

- **Quant** supplies the existing conditional Gaussian settlement probability and uncertainty. **Chronos** reports official partial-window progress and the required average. **Sentinel** summarizes feed freshness, measured factor coverage and independent model disagreement.
- **Prime**, **Vision**, **Cortex**, **Phantom**, **Leviathan** and **Reversal** contribute bounded observations using existing calculations. Phantom's Gaussian and Student-t simulation estimates stay shadow research. **Ghost** surfaces numerical rejected breakouts already recognized by Prime. **Paradox** compares fresh observed contract pressure with the main Gaussian lean as opposing evidence.
- **Echo** uses the existing on-demand Cortex Recall tool. **Nemesis** reports error counts by observed volatility regime in the offline evaluator. **Evolution** retains the existing finalized-outcome, replay and test-lab workflow.
- **Hydra**, **Domino**, **Velocity** and **Catalyst** require licensed, timestamp-aligned liquidation, cross-market or calendar data. Their absence contributes no signal. A Kalshi midpoint remains a market benchmark, never an independent forecast.

The structured summary labels source clocks, age, version, horizon and validation status. When official reference observations are stale, unavailable or received after the decision timestamp, Apex emits no independent probability. New eligible private JSONL checkpoints attach a compact attribution and preserve prior records and IDs. Timeline and existing live observations update on the original Streamlit cadence. Recording remains governed by the host's existing data-retention settings.

## Offline research

Use the existing `oracle_adaptive_report` command from an authorized private ledger and a holdout timestamp declared in advance. Each asset and checkpoint is evaluated separately. Apex fits an L2-regularized correction with a fixed Gaussian logit offset. Feature scaling and fitting happen before a separate calibration window. The holdout starts later, and no result may cross the fit/calibration or calibration/holdout boundary.

The reference-only model, regime experts and Gaussian/residual Bayesian mixture are compared to the same Gaussian predictions. Regime experts use the pooled model in sparse strata. The Bayesian mixture assumes conditional independence for its calibration likelihood, so its weights should not be treated as uncertainty estimates. Prime blends reuse the existing joint-error weights as a paired comparator. Market-informed evaluation uses a separate matched cohort, with reference and flow ablations and the contemporaneous midpoint. Reports retain paired block-bootstrap scores, calibration bins and regime counts. Nemesis counts are associations, not causal explanations. No production fitting, model promotion, external data ingestion or new secrets are enabled by Apex.

Reproduce the paired synthetic residual run with:

```sh
python -m oracle_apex_stress --per-scenario 300 --seed 3142
```

The run used 3,900 paths, scoring 1,950 independent held-out paths at each checkpoint. Apex reduced Brier at 900, 180 and 60 seconds but increased it at 600, 300, 30 and 10 seconds. It was not promoted. The public scheduled ledger had zero matched forecasts and finalized outcomes, so real predictive accuracy and reversal lead time remain unmeasured. Existing reversal benchmarks and the separate 100,800-scenario stress report remain in Test Lab. HMM, Hawkes, particle filters, extreme-value and other proposed methods are outside this increment.
