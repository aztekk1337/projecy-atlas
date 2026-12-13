# Kalshi-first production activation

Atlas defaults to Kalshi contract forecasts. Coinbase contract research is an optional fallback when official index ticks are unavailable. The production model, official settlement results and experimental estimates retain separate records.

## Install on an existing host without SQL

Use an already-owned always-on Linux machine. From the Atlas checkout, put the following values in the host's private environment or a gitignored Compose `.env` file with permissions `0600`. Supply the existing signing key and webhook through the host's secret manager. The same settings apply to Streamlit secrets where appropriate.

| Setting | Value |
|---|---|
| `ATLAS_KALSHI_AUTHORIZED` | `true` for authorized Kalshi market data |
| `ATLAS_KALSHI_KEY_ID`, `ATLAS_KALSHI_PRIVATE_KEY` | Existing Kalshi signing credentials |
| `ATLAS_CFBENCHMARKS_AUTHORIZED` | `true` only after confirming permission to use the official reference feed |
| `ATLAS_CFBENCHMARKS_5HZ_AUTHORIZED` | `false` by default. Set `true` for an authorized comparison against 1 Hz |
| `ATLAS_QUANT_SHADOW_AUTHORIZED` | `true` when retention of official reference-derived research is authorized |
| `ATLAS_COINBASE_AUTHORIZED`, `ATLAS_COINBASE_CONTRACT_RESEARCH` | Leave both off for Kalshi-only. Both must be true for the optional Coinbase research estimate |
| `ATLAS_DISCORD_WEBHOOK_URL` | Existing webhook in the collector secret store |
| `ATLAS_ORACLE_DATA_DIR` | Omit the override in Compose to use mounted `/var/lib/atlas`. Outside Compose, use an absolute path on a writable persistent disk |
| `ATLAS_ORACLE_DATABASE_URL` | Unset for JSONL |

With Docker Compose installed, run:

```sh
ATLAS_BUILD_SHA="$(git rev-parse HEAD)" docker compose --profile collector up -d --build
docker compose --profile collector exec oracle-collector python -m oracle_admin check-collector
docker compose --profile collector exec oracle-collector python -m oracle_admin check-reference --seconds 20
```

The dashboard listens at `http://127.0.0.1:8501` and shares the existing `atlas-data` named volume with the collector. Reuse the same Compose project name and volume if already running Atlas. Avoid `docker compose down -v`. Outside Docker, install the repository requirements and run `python -m oracle_collector` as one supervised service. Run the dashboard using `ATLAS_ORACLE_EXTERNAL_COLLECTOR=true python -m streamlit run app.py --server.address=127.0.0.1` with the same persistent directory.

## Diagnose Kalshi entitlement

The reference subscriptions use the same read-only authenticated WebSocket as the market quotes. A successful market-data connection alone does not confirm CF entitlement. Open **Infrastructure health → Kalshi reference feed** or use the command above on the credentialed host. Inspect the 1 Hz and optional 5 Hz rows for BTC, ETH, SOL and XRP. The panel distinguishes missing or invalid local signing configuration, denied authentication, a rejected channel, a missing index, awaiting ticks and stale data. It reports the last received source delay and rolling tick count. A sequence gap replaces only the affected reference subscription.

The [1 Hz feed](https://docs.kalshi.com/websockets/cfbenchmarks-value) carries the official settlement-window fields. The [5 Hz feed](https://docs.kalshi.com/websockets/cfbenchmarks-value-5hz) carries raw ticks for a supported subset including all four Atlas assets. The fast feed is diagnostic only in this release. Atlas does not substitute fast ticks for settlement-window observations. A passing 1 Hz CLI check means the configured assets delivered recent ticks during the probe. It does not certify the statistical model. If Kalshi denies either channel, confirm existing entitlements with Kalshi before considering a purchase.

Optional Coinbase research takes a recent completed Coinbase USD candle and an EWMA volatility proxy. It abstains during the final settlement minute, since those candles do not provide the official partial window. The separately labeled Gaussian and Student-t estimates are experimental. Collector checkpoints are stored in `kalshi-coinbase-research.jsonl` and resolved only against official finalized Kalshi outcomes.

## Discord verification

Check the collector's webhook and state directory using the [Discord setup guide](discord.md). For a restricted operator dashboard, you can enable its existing **Test Discord Connection** button with `ATLAS_DISCORD_ALLOW_TEST=true` and `ATLAS_DISCORD_DASHBOARD_WEBHOOK_URL` on the Compose host. Verify one forecast ID and its matching settlement in the channel and in the local journals. The Kalshi digest reports trailing 1-day and 7-day accuracy, with experimental results separately labeled. Restart the collector and confirm old message IDs remain deduplicated. The JSONL journals are authoritative.

## Existing Streamlit Cloud deployment and remote storage

A path in Streamlit Community Cloud's container does not satisfy durable, shared JSONL storage. Atlas coordinates writes using local filesystem locking, append and fsync. Cloud-drive synchronization, WebDAV mounts and object-storage mounts must not be used as a shared live ledger without proven equivalent semantics.

### Use existing hardware for Streamlit Cloud history

Atlas provides an optional read-only HTTPS history bridge. The external collector owns the authoritative JSONL on an existing hardware volume, resolves checkpoints and sends Discord messages. Streamlit reads a recent snapshot for the Kalshi performance dashboard, and live chart probabilities still use the authorized CF feed directly. No paid service or remote database is required if an existing machine and HTTPS ingress are available.

1. Start the collector as described above. Keep the history server on that same machine. Configure its private environment with the same `ATLAS_ORACLE_DATA_DIR` or existing contract archive path, and set `ATLAS_ORACLE_HISTORY_TOKEN` to a random secret of at least 32 characters. Use a different secret from the webhook and Kalshi credentials.
2. Run `python -m oracle_history_snapshot --port 8764` as a supervised service. It listens only on loopback. Use an existing HTTPS reverse proxy to forward only `/oracle-history/` to `http://127.0.0.1:8764`, preserving the request path and `Authorization` header. Keep TLS verification enabled. Restrict access with rate limits at the ingress, and omit request authorization headers from its logs. Do not expose port 8764 directly.
3. In Streamlit secrets, set `ATLAS_ORACLE_HISTORY_URL="https://YOUR_EXISTING_HOST/oracle-history"`, `ATLAS_ORACLE_HISTORY_TOKEN` to the same secret, and `ATLAS_ORACLE_EXTERNAL_COLLECTOR="true"`. Leave local ledger paths unset on Streamlit Cloud. Configure Discord only on the collector to avoid duplicate delivery paths. Restart the Streamlit process after changing secrets.
4. Open **Performance & prediction log** and select **Experimental math** or **Validated ML**. A remote snapshot includes up to 1,000 records per asset and group, with matched finalized results. The dashboard labels the window. The full historical ledger and webhook receipts remain on the collector.

Keep backups private and follow the [backup and recovery procedure](quant-v3.md#backup-and-recovery). If existing HTTPS ingress is unavailable, use the temporary mode on Streamlit Cloud or run the dashboard beside the collector. No cloud storage account was provisioned. To verify a managed Streamlit rollout, sign in to the app, compare **Build commit** with GitHub, then verify the live 1 Hz source and a persisted forecast with its finalized outcome.

## Experimental YES and NO without storage

After the 1 Hz reference feed is live, open **Oracle → Live chart → Kalshi contract**. The **Experimental settlement probability** card refreshes every second independently of SQL, JSONL, Discord, and the validated machine-learning forecast. It requires an official contract, a reference tick no older than three seconds, and at least 30 observed ticks over at least 28 seconds after any gap. It estimates dollar variance per second with a 30-second EWMA and allows actual millisecond tick times. It conditions on the official quarter-hour partial average and count when those observations become available. A missing or inconsistent partial window pauses the estimate. The Student-t Monte Carlo band describes simulation sampling uncertainty. Neither probability is validated or derived from Kalshi quotes.

- **Calculation only:** Keep authorized Kalshi and CF Benchmarks settings. No recording secrets or storage are required.
- **Temporary recording:** Set `ATLAS_QUANT_SHADOW_AUTHORIZED="true"` only when retaining derived observations is permitted. With neither a writable research archive nor an external collector owning that archive, the dashboard holds the 15-, 10-, 5- and 1-minute checkpoint records in process memory and checks completed contracts against finalized Kalshi outcomes. It can lose all records on sleep, restart or redeploy. When the bounded in-memory ledger is full, additional records require a restart or a persistent volume.
- **Persistent recording:** Use the writable JSONL setup above. Enable `ATLAS_QUANT_SHADOW_AUTHORIZED="true"` on the collector. The collector journals versioned checkpoint estimates in `quant-shadow-forecasts.jsonl` and verifies them against the existing Kalshi settlement journal. It keeps prior research versions intact. The performance page separates experimental model versions from validated ML and supports local or remote history.
- **Discord:** Set `ATLAS_QUANT_DISCORD_AUTHORIZED="true"` only if sharing these derived research estimates is permitted. With persistent recording, configure the existing `ATLAS_DISCORD_WEBHOOK_URL` on the collector. For temporary-only delivery, put both settings in the Streamlit server's secrets. The webhook publishes experimental forecasts and official results with checkpoint IDs. Retries and deduplication survive restarts only with persistent storage.

The quote model, Coinbase opt-ins, production confidence gates and trading policy remain independent of these settings.

## BTC five-minute lock

On the existing persistent collector, deploy the updated code with the same authorized Kalshi and CF Benchmarks settings and `ATLAS_QUANT_SHADOW_AUTHORIZED=true`. The BTC lock worker shares the existing socket and stays independent of the settlement REST requests. From 5:00 to 4:45 remaining it records one experimental pick per observed BTC contract. A near-even estimate abstains, a stale feed gets a brief recovery window, and an observed contract with no committed pick is marked missed. There is no historical lock backfill. Contracts the collector never saw are outside lock coverage.

Open **BTC → Prediction History** for finalized results, pick coverage, misses, and CSV export. The existing experimental history continues to show the 10-minute and 1-minute checkpoints. The optional Coinbase BTC-USD history requires `ATLAS_COINBASE_AUTHORIZED=true` on the dashboard. It measures the first open to the last close of complete quarter-hour intervals. Keep the separate Kalshi result column for scoring. If using remote history, restart the history bridge on the collector with the same updated code. Both new JSONL journals are included by the existing private backup utility.
