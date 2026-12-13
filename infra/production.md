# ATLAS LIVE production activation

## Dashboard without a prediction ledger

To display forecasts without recording them, leave both `ATLAS_ORACLE_DATABASE_URL` and `ATLAS_ORACLE_DATA_DIR` unset on Streamlit. With Compose, set `ATLAS_ORACLE_DATA_DIR=` and leave `ATLAS_ORACLE_DATABASE_URL` unset before starting the dashboard. Fresh Coinbase-based forecasts are labeled a preview-only warning in the card and chart. Kalshi connectivity is configured independently. Prediction history, live performance reporting, and the background collector require a persistent ledger. The [Discord setup guide](discord.md) covers JSONL storage and its volume backups.

## PostgreSQL setup

Use an existing dedicated PostgreSQL 14–17 database with durable storage. Match the backup client's major version to the server if using a newer PostgreSQL release. Use a TLS-verified connection for a remote database. For example, configure the credential through the host's secret manager with the PostgreSQL URI option `sslmode=verify-full` and the provider CA when required. Production initialization uses the owner connection. The app and backup services use separate, limited roles.

1. In an operator shell, inject the database owner URI as `ATLAS_ORACLE_DATABASE_URL` from the secret store. Run `python -m oracle_admin init` from the release checkout.
2. Connect to that same database as the owner with `psql`. Run `\i infra/production_roles.sql`, then use `\password atlas_oracle_app` and `\password atlas_oracle_backup` at the interactive prompts. Do not place passwords in SQL scripts, shell arguments, or Git.
3. Store the runtime URI for `atlas_oracle_app` as `ATLAS_ORACLE_DATABASE_URL` on the dashboard and collector. Set `ATLAS_ORACLE_MANAGED_SCHEMA=true` so the runtime role does not attempt migrations. Run the owner initialization again when a release adds a schema change. Do not place the owner or backup URI on the dashboard.
4. Set `ATLAS_COINBASE_AUTHORIZED=true` after confirming that Coinbase's terms permit the intended audience and use.

## Collector hosting

Use an existing always-on Docker host with sufficient resources, or create an approved always-on worker through a hosting account. This repository does not create paid services.

- On an existing host, inject the runtime secrets into the shell from the host's secret manager and run `docker compose --profile collector up -d --build`. The two services restart automatically after host or process restarts. Oracle reconnects to the database on the next operation after a transient outage. The app listens on localhost and can sit behind an existing authenticated TLS reverse proxy.
- On an approved Render account, create a **Background Worker** and connect this repository and the intended release branch. Select the Docker runtime, `Dockerfile` at the repository root, and set Docker Command to `python -m oracle_collector`. Add the runtime database URL and Coinbase authorization flag as secret environment variables. Set `ATLAS_ORACLE_MANAGED_SCHEMA=true` and `ATLAS_ORACLE_WORKER_ID=render-collector`. Use an always-on plan approved by the account owner before creating the worker.
- If the dashboard remains on Streamlit Community Cloud, set the same runtime database secret and `ATLAS_ORACLE_EXTERNAL_COLLECTOR=true` there. Streamlit can sleep. Keep the worker independent of the dashboard.

Run `python -m oracle_admin check-collector` with the runtime environment to check the heartbeat. Check **Oracle → Infrastructure health** for connection state, exchange latency, database status, collector uptime, and the most recent issue and resolution. For a rollout, close all dashboards, observe advancing prediction and resolution timestamps, restart the worker and dashboard, and confirm prior ledger rows remain.

### Automatic verification

The System Health view refreshes its evidence checks every 30 seconds while open. A successful ledger read is not a successful collector: check committed heartbeats, recent direction forecasts and saved direction results separately. The confirmed-call checks inspect the recent persistent Kalshi archive and only count official finalized outcomes; a call pending more than 30 minutes after close is flagged for review, not guessed. A quiet market or disabled Coinbase experiment can legitimately leave checks waiting.

Run `python -m oracle_admin check-verification` from the same configured worker environment for a JSON report (nonzero unless all evidence checks pass). Schedule it on an existing worker host if unattended checks are needed. The contract worker already polls official settlements roughly once a minute. PostgreSQL now stores both direction forecasts and the immutable Kalshi contract journals (input samples, validated and experimental forecasts, locked and confirmed picks, finalized settlements, authorized research coverage and book samples). The same database URL activates this backend on the dashboard and collector. No additional database is required.

For an existing JSONL deployment, stop all writers, privately back up the original directory, initialize the updated schema, and run `python -m oracle_admin migrate-contracts` with the database URL and the existing directory configured as `ATLAS_ORACLE_CONTRACT_DATA_DIR`. The import keys are immutable and idempotent; an identity conflict aborts that journal, and no source file is removed. Run it before starting upgraded writers. Old process-only temporary records cannot be recovered after restart. The Discord delivery outbox, finance monitor and reversal event files still require their separate persistent filesystem when enabled. In managed-schema mode re-run owner initialization and grants before deploying.

The SQL archive does not keep the worker running: keep an independently supervised host if you need uninterrupted coverage, and configure both app and worker with the same runtime database secret. PostgreSQL cannot recover calls that were never observed when the worker was offline.

## Kalshi secrets

1. In the authorized Kalshi account, create an API key under the account's API Keys settings. Choose a market-data-only scope if the account offers one. Keep the downloaded private key in a secure location.
2. In the Streamlit app's **Settings → Secrets**, enter these settings. The examples are placeholders. Use the complete PEM as a multiline literal and keep its original line breaks.

```toml
ATLAS_KALSHI_AUTHORIZED = "true"
ATLAS_KALSHI_KEY_ID = "your-key-id"
ATLAS_KALSHI_PRIVATE_KEY = '''
-----BEGIN PRIVATE KEY-----
PASTE THE KEY BODY IN STREAMLIT SECRETS ONLY
-----END PRIVATE KEY-----
'''
```

3. On a container host, put the equivalent values in its secret manager and inject them at runtime. The app accepts a multiline PEM or a PEM with literal `\n` separators. Keep the key out of Git, Docker build arguments, logs, and chat. The app uses the key to sign the WebSocket handshake and subscribes to market-data channels only.

## Automatic backups and restore

1. Mount a private persistent backup directory. It should have encrypted storage and off-host replication if loss of the machine is in scope. Write a private libpq service file with mode `0600` outside the checkout, using the **backup** role. Provide a CA path inside the backup container or use its trusted system CA when appropriate.

```ini
[atlas_backup]
host=your-database-host
port=5432
dbname=your-atlas-database
user=atlas_oracle_backup
password=your-backup-role-password
sslmode=verify-full
```

2. Set `ATLAS_BACKUP_SERVICE_FILE` to that file and `ATLAS_BACKUP_DIRECTORY` to the private destination. Start `docker compose --profile collector -f compose.yaml -f compose.backup.yaml up -d`. The backup service dumps at startup and every 24 hours by default, validates the archive, writes a SHA-256 checksum, and retains completed backups for 30 days. Failed backups retry after five minutes. Protect the directory as it contains the prediction database.
3. Restore to a fresh database before attempting recovery on production. In the backup folder, run `sha256sum -c atlas-oracle-<stamp>.sha256`, then `pg_restore --exit-on-error --no-owner --no-acl --dbname=service=atlas_restore atlas-oracle-<stamp>.dump` using an owner-only restore service entry. Verify forecasts and outcomes, reapply grants, and switch the runtime secret only after the restore is verified.

## Production latency

The health panel reports exchange-to-server median, p95 and maximum for up to 512 observations per active connection and asset. For trade-to-chart latency, run the browser probe against the actual production URL from a clock-synchronized machine with Playwright installed:

```sh
node infra/measure_latency.cjs https://your-atlas-app.streamlit.app/ 60
```

The script reports median, nearest-rank p95, maximum and sample count from distinct live events. Test from a region relevant to viewers. A local staging measurement does not establish production latency.
