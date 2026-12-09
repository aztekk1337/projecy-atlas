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

A no-new-cost option is to keep the single writer and durable volume on existing hardware. If the existing hardware already provides an authenticated HTTPS endpoint, the hosted Streamlit dashboard can in principle read a restricted export over HTTPS with a server-side token. Atlas currently expects local files and has no remote snapshot reader. This approach would require that reader, an authenticated export route, scoped credentials and a freshness check. A private object-storage bucket can also carry versioned backups or published snapshots. Free allowances vary and overages may incur charges. No account or service was provisioned for this release.

Until a remote reader is implemented, run the dashboard and collector together on the existing hardware for durable recording. Keep backups private and follow the [backup and recovery procedure](quant-v3.md#backup-and-recovery). To verify a managed Streamlit rollout, sign in to the app and compare **Build commit** with the release on GitHub. Then check the authorized 1 Hz feed, collector heartbeat, resolved record and Discord delivery from that same deployment.
