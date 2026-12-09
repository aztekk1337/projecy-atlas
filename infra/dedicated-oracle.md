# Atlas Oracle release and validation record

Atlas production now has six Kalshi-only views. The earlier dashboard and manual legacy simulation workflows remain in the repository. Scheduled paper and BLOODHUNT runs are disabled in the workflow definitions. The Oracle collector and Discord notifications are read-only. Coinbase and BLOODHUNT notification behavior can be retained on a separate legacy collector by setting `ATLAS_LEGACY_DISCORD_ALERTS=true`.

## Run and verify

Follow [production activation](production-activation.md) for an already-owned host, its persistent JSONL volume, the optional read-only history bridge for Streamlit Cloud, and the Kalshi signing and CF entitlement setup. For a Compose build, pass `ATLAS_BUILD_SHA="$(git rev-parse HEAD)"` and `ATLAS_BUILD_REF="$(git branch --show-current)"` when building the dashboard image. Without Git metadata or an injected value, the app reports that the build branch is unavailable.

Run `python -m oracle_admin check-reference --seconds 20` on the authorized host to test the official feed. The **System Health** page shows measured exchange-to-server latency and CF diagnostics separately. A quote refresh on the one-second fragment is distinct from WebSocket ingestion. The chart receives probability samples only when research collection is authorized. Missing observations, closed contracts, and stale data are not treated as new predictions.

Use the opt-in **Test Discord Connection** button on the operator dashboard, or run `python -m oracle_admin test-discord` from a credentialed host for one diagnostic. Confirm a `sent` result and returned message ID. Prediction and verified-result messages include a common logical prediction ID. Discord status records separately track pending, uncertain, most recent accepted, and most recent failed delivery. An uncertain send is not automatically retried. Configure the webhook only in the intended server’s secret store.

## Offline accuracy audit

The supplied `atlas_probability_audit.py` has been integrated and extended with paired contract and circular time-block bootstrap intervals. The attachment SHA-256 was `af73e7c81476a57b9f50d00769874d9048ebf7d7ad018728f2d067def4140c0c`. In **Prediction History**, export **verified forecasts for probability audit**. Run:

```sh
python atlas_probability_audit.py /path/to/verified-forecasts.csv
```

The audit accepts exact immutable issuance times within the checkpoint window, matching contract/model IDs, official finalized outcomes, and optional market midpoints and index levels as observed at issuance. It compares models with the market only on common rows and groups results by asset, horizon and model version. The experimental journal includes 15, 10, 5, 3, 1 and 0.5 minutes. The validated ML checkpoint gates are unchanged. The neutral band is strictly between 45% and 55%. Directional accuracy excludes neutral forecasts. Proper probability scores include them.

The available public Kalshi REST audit returned 19 finalized and supported outcome records (5 BTC, 5 ETH, 5 SOL, 4 XRP) from 20 queried records. No authorized point-in-time forecast, reference and midpoint archive was available for these contracts. **Zero real forecasts were scored.** Public finalized labels alone cannot establish accuracy, calibration or performance against the midpoint. Use the independently configured collector export and a forward holdout before considering promotion. The existing backfill accepts authorized point-in-time CF inputs.

## Acceptance evidence and gaps

| Check | Evidence |
|---|---|
| Production app | Direct URL redirected to Streamlit sign-in. Deployed revision, app settings, actual WebSocket behavior, and collector lifecycle could not be inspected. |
| Discord | One diagnostic was delivered through the user-supplied webhook and Discord returned a message ID. Production collector delivery, reconnect alerts, and live prediction-to-settlement notifications remain to be verified on the credentialed host. |
| Official settlements | Verified support and finalized results against the public Kalshi API. No production forecast was paired to these outcomes. |
| Probability compute | 200 fixture-based evaluations of conditional Gaussian and two 2,048-path simulations measured 8.145 ms median, 10.227 ms P95 and 16.709 ms max. Peak Python-process RSS was 240,756 KiB, including imports. These are local compute measurements and do not measure the production Streamlit or WebSocket path. |
| Validation boundary | Experimental Gaussian, simulations, empirical resampling, volatility and state-space research remain separate from the existing validated ML gate. Fitted GARCH/HAR, cross-exchange lead-lag and calibrated ensembles lack independent authorized holdout evidence. No experimental model was promoted. |
| Storage | Persistent and temporary forecasts are separated and official settlement resolution uses the Kalshi result. The real production volume, backups, and optional Cloud history bridge need verification on the host. |

See [Quant V3 research](quant-v3.md) for candidate assumptions, validation procedures, and private local backup instructions.
