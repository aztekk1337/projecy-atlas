# Oracle V2 contract mode

Open **ORACLE → Kalshi contract** to see the active ticker, official opening and closing times, a shared countdown, the official target, and Kalshi YES/NO quotes. **Coinbase direction research** retains the 15-minute exchange-price forecast. Its probability answers a different question.

Supported contracts compare the official CF Benchmarks final-minute average rounded as specified in that contract with the opening target. Atlas uses the official Kalshi floor strike and finalized settlement values. The chart displays the authorized reference index with the contract target overlay. Stale or missing index and volume observations suppress estimates. A 15 percentage point gap between a validated estimate and the same contract’s live YES midpoint is flagged for review.

## Deployment and Discord

1. Keep `ATLAS_KALSHI_AUTHORIZED=true`, `ATLAS_KALSHI_KEY_ID` and `ATLAS_KALSHI_PRIVATE_KEY` in the dashboard and collector server-side secret stores. Confirm the account is entitled to Kalshi’s [CF Benchmarks WebSocket channel](https://docs.kalshi.com/websockets/cfbenchmarks-value) and authorized to use and display its data before setting `ATLAS_CFBENCHMARKS_AUTHORIZED=true` for both services.
2. In Discord, open **Server Settings → Integrations → Webhooks → New Webhook**. Select the alert channel, copy the URL, and save it as `ATLAS_DISCORD_WEBHOOK_URL` in the collector’s secrets. Keep the full URL private.
3. Mount persistent storage in the dashboard and always-on collector. With Compose, both use the existing `/var/lib/atlas` volume. Set `ATLAS_ORACLE_DATA_DIR` and optionally `ATLAS_DISCORD_STATE_DIR` to the mounted paths. Omit `ATLAS_ORACLE_DATABASE_URL` for JSONL storage. The contract journal uses `ATLAS_ORACLE_CONTRACT_DATA_DIR` when specified, then the Oracle or Discord storage path.
4. On the existing Compose host, run `docker compose up -d --build dashboard oracle-collector`. On another host, deploy Streamlit and run `python -m oracle_collector` as an always-on service using the same mounted storage. Verify an immutable forecast ID in `kalshi-forecasts.jsonl` matches the corresponding Discord embed. After Kalshi finalizes the market, verify the same ID and official index in the result embed. See the [Discord guide](discord.md) for delivery retries and bot setup.

Models are per asset. Atlas evaluates chronological holdouts using finalized official settlements, scores 15-, 10-, 5- and 1-minute checkpoints, and gates other live estimates by time bands validated on the holdout. Model validation and live forecast results have separate tables. Only recorded checkpoint forecasts and verified settlements go to Discord. Until a checkpoint or time band passes validation, the corresponding estimate stays unavailable.

## Historical training

Use `python -m oracle_contract_backfill /path/to/licensed-inputs.jsonl` with the same persistent archive. Each row requires the official `ticker`, ISO UTC `as_of`, CF `index` identifier, sorted `ticks` containing numeric `price` and UTC epoch-millisecond `source_ms`, and exact `volume_ticker` with `volume_observation` containing numeric cumulative `volume` and its UTC epoch-second `source`. In the last minute each relevant tick also needs Kalshi’s `window` with `window_start_ts_ms`, `window_end_ts_exclusive`, `window_size` and `value`. Supply only observations available by `as_of`. The importer retrieves the finalized labels from Kalshi and writes historical features and outcomes. It does not publish or backdate live forecasts.
