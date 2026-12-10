# Oracle Prime additive research

## Existing Atlas components

| Layer | Existing production or research implementation |
| --- | --- |
| Quant | `oracle_contract_model.py` and `oracle_model.py` supply logistic contract and legacy direction models. `oracle_quant_math.py` and `oracle_quant_adapter.py` supply correlated conditional Gaussian settlement, partial windows, EWMA, sensitivity, and simulations. `oracle_quant_candidates.py` contains Bayesian, Kalman, GARCH and HAR-RV research. |
| Vision and Pulse | `oracle_terminal.py` and `oracle_chart.py` power TradingView. `oracle_factors.py` contains multi-window returns, acceleration, RSI, EMA, MACD, Bollinger, and range factors. |
| Flow, Nexus and Spectre | `market_streams.py` supplies Kalshi book, flow, trades and Coinbase streams. `oracle_reference.py` handles authorized CF 1 Hz and optional 5 Hz subscriptions. `oracle_contract_data.py` verifies official terms and finalized settlements. Coinbase direction and proxy research stay separate. |
| Chaos and Foresight | Realized volatility and regime proxy are in the factor registry. Quant research includes Gaussian and Student-t simulation, jump diffusion, block bootstrap and conditional range estimates. Quote research uses ridge and boosting against no-change. |
| Memory | `oracle_jsonl.py`, `oracle_contract_service.py`, `oracle_quant_capture.py` and `atlas_scheduled.py` manage scheduled, collector and research records. Temporary sessions are handled separately. |
| Evolution | Quant walk-forward, paired bootstrap, factor ablation, replay, calibration, and the existing model registry remain available. |
| Reliability | Feed watchdog, worker supervision, private backups, soak monitoring, and Streamlit health status remain in place. Atlas Discord uses its existing outbox, retry, deduplication, and heartbeat paths. |

## New observations and consensus

Prime reads only the existing shared feed and adds a bounded shadow snapshot to new research checkpoints. Set `ATLAS_ORACLE_PRIME_ENABLED=false` in the process environment to turn off the new observations. Existing checkpoint IDs and model versions are unchanged. Production forecasting does not consume the Prime output.

Chart observations aggregate up to 360 existing timestamped official index points into complete 5-, 15-, and 60-second bars. No missing observations are interpolated. A close outside the preceding four completed bars is a breakout observation. Crossing a boundary then closing back inside is a rejection observation. The displayed slope is five-bar least squares. These are numerical index bars and have no trade volume. The robust latest-return score compares the move to the median and scaled MAD of seven prior five-second returns. It is an anomaly diagnostic without a fitted cutoff.

The conditional Gaussian and Monte Carlo estimates retain separate meanings. Prime reports their probability range and keeps the fresh same-contract Kalshi midpoint comparison separate. Probability derivatives use the last three distinct reference timestamps within a browser session and reset on gaps or contract rollover.

The offline evaluator fits nonnegative sum-to-one consensus weights on a fixed five-percentage-point grid. The joint residual second-moment matrix penalizes correlated errors. A small fixed regularizer favors the Gaussian in near-ties. Calibration fits on a later settled window before the predeclared holdout. The held-out comparison reports paired Brier, log loss and uncertainty against Gaussian. Use the existing `python -m oracle_quant_evaluation` command. No automatic promotion or live fitted consensus is enabled.

Cross-exchange additions, cancellation inference, volume-confirmed structures and fitted regime simulations need reliable additional observations or further evaluation. The synthetic tests exercise causal data handling and mathematical invariants. They do not establish real-market forecast quality.
