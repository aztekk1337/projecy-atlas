# Oracle Cortex shadow research

Cortex extends the existing Oracle program. The audit in [Oracle Adaptive](oracle-adaptive.md) documents the probability dependencies, and [Oracle Prime](oracle-prime.md) inventories the existing layers. The live Gaussian still depends on the official target, fresh reference, measured volatility and verified averaging window. The validated ML view, scheduled ensemble, Monte Carlo estimates, existing research consensus and Reversal Radar remain independent. Cortex applies no weights and promotes no model.

| Layer | Integrated scope |
| --- | --- |
| Precognition / Reflex | Strict retrospective opposite-band labels at 5, 10, 15, 30, 60 and 180 seconds. Multi-window probability motion uses the existing Radar samples. Existing CUSUM and live risk status stay in place. No validated explicit price or forecast flip probability. |
| Phantom / Chronos | Eight bounded, deterministic-seed hypothetical path scenarios use the exact remaining settlement schedule and the observed official sum. Grid touch excludes between-grid crossings and is separated from the rounded settlement outcome. Time phase and conditional shifts to 45%/55% use existing adaptive math. |
| Recall | Supplied robust-scaled analog search, with separate source times, arrival times and label availability. Uses probability distance and velocity where present. The current contract and future labels are excluded. It returns a raw historical frequency only with at least 40 comparable distinct contracts. |
| Sentinel | Reports input availability, short-to-medium volatility ratio and existing independent model spread. It does not assign a calibrated reliability score. |
| Hive / Evolution | Existing Prime consensus, block-bootstrap benchmark and chronological calibration remain the evaluation path. This change adds a fixed-cutoff Recall study against a matched prior frequency. |
| Instinct / Synapse | Existing factor regime proxy, Kalman research, Kalshi and authorized CF Benchmarks integration remain. Reliable cross-exchange alignment and fitted regime-transition models are outstanding. |

Use `ATLAS_CORTEX_SHADOW=true` in server settings to show the optional panels beneath the forecast. Phantom runs on demand with 256 paths per shock and a per-session cooldown. It applies explicit hypothetical drift, scale, jump and mean-reversion assumptions. Results are conditional on the scenario, not calibrated or combined probabilities. Existing Discord rule-based warning, confirmation, cancellation and official settlement notifications are preserved.

## Private historical analogs

Enable the existing authorized reversal recording and keep its source journals private. Prepare and evaluate an index away from market ingestion:

```sh
python -m oracle_cortex_recall /private/atlas/data BTC --days 7 --output /private/atlas/recall/BTC.json
python -m oracle_cortex_validation /private/atlas/recall/BTC.json --holdout-start 2027-01-01T00:00:00Z
```

Choose the cutoff before inspecting scores; the date above is an example. Repeat for other assets. The builder scans at most 14 UTC shards and retains at most 12,000 examples per asset. The UI loads a bounded cached index and searches only on request. Set `ATLAS_CORTEX_RECALL_DIR` on the Streamlit host only if release of the aggregate matches is authorized. Keep the directory server-local and out of Git and the static assets directory. The optional panel displays results for at most 60 seconds and labels their age.

The supplied research package tests were run in isolation. Atlas preserves the 20 supplied tests for newly adopted helpers. The three descriptive paired-scoring tests covered a helper that Atlas did not import because it already has a richer paired evaluator. The stricter Recall bridge requires every one-second window slot, with no duplicate source seconds or out-of-order arrivals. This conservative design can reduce coverage substantially.

The public scheduled ledger had zero retained predictions or finalized matches at the time of integration. No real holdout is available in this environment. First live benefit, lead time under real conditions, competing-risk models, particle filters, Bayesian change-point detection, calibrated reliability, and new Discord weakening alerts remain unverified or unimplemented. No production score or model weights were altered.

## Measured integration checks

The existing 100,800-path adaptive stress run was repeated. A separate matched sample used 32 paths each from 13 eligible synthetic scenarios (seed 2218) at 30 seconds remaining. On its 416 scored paths, Gaussian Brier was 0.0228084 and Phantom's uncalibrated 256-draw random-walk scenario was 0.0227010. This close result does not establish an improvement. Local Phantom calculation latency for all eight scenarios was 1.37 ms median and 2.44 ms at the 95th percentile, at that checkpoint only. The private index and public holdout had no real matched outcomes available for scoring.
