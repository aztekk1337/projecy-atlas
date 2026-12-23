# Oracle Reversal Radar

The dashboard reads the existing independent conditional settlement forecast. A forecast flip is a change from an established YES or NO band to the opposite band, confirmed by at least four distinct source observations spanning at least three seconds. Band defaults are 55% and 45%; internal research variants can use the Radar Thresholds configuration. An early warning uses a temporary crossing or weakening within ten percentage points of 50% with adverse velocity and a one-sided cumulative sum. Fresh Leviathan absorption/exhaustion, micro-candle rejection, spot CVD divergence and Bayesian online changepoint scores can also raise a warning while YES remains above 55%, without changing the displayed settlement probability. There is no special final-minute model: the existing official partial settlement computation still determines the input probability.

Warnings and cancellations describe this rule, not predictions of a market or settlement event. The raw YES/NO probabilities continue to display. Radar clears its contract state on rollover and abstains when Oracle does or the reference age exceeds three seconds. Source timestamps, not UI reruns, drive persistence. The panel shows measured order flow, volatility, price acceleration and numerical chart structure only when available. Optional timeline markers are browser-local.

## Private recording and Discord

On the persistent collector, set `ATLAS_REVERSAL_RECORD_AUTHORIZED=true` only when the data license permits retaining derived second-by-second observations. Use the existing private Oracle data directory, authorized Kalshi authentication and official reference feed. Samples are sharded by UTC day; immutable events use `reversal-events.jsonl`. Review disk growth and retention. These raw journals are not part of the public scheduled GitHub state.

To enable warning, confirmation and cancellation alerts, also set `ATLAS_QUANT_DISCORD_AUTHORIZED=true` and `ATLAS_REVERSAL_DISCORD_AUTHORIZED=true` on the collector, with its existing private webhook secret. Authorize this redistribution separately. The publisher uses the existing durable outbox and per-asset, per-event one-minute cooldown. Existing original forecast and official settlement notifications remain separate.

## Evaluation

```sh
python -m oracle_reversal_evaluation /private/atlas/data BTC --holdout-start 2027-01-01T00:00:00Z
```

Use a predeclared cutoff and run per asset. At every horizon (5, 10, 15, 30, 60 and 180 seconds), the evaluator uses one eligible observation per contract and requires follow-through coverage before expiration. It compares calibrated, regularized logistic candidates against a simple contemporaneous 50% crossing and reports a motion-only ablation. Training, calibration and holdout windows are chronological and purged. Reported metrics include lead time, accuracy, precision, recall, false-positive rate, Brier score, log loss, and reliability bins. No live probability is shown until validation and explicit promotion. Forecast reversals and official settlement correctness remain separate research targets.

The evaluator also reports a pre-reversal warning score, warning lead time, and an optional `--prereversal` logistic variant that consumes the new bounded features. First-passage and Monte Carlo flip models remain research work. Existing Oracle settlement simulation remains available.
