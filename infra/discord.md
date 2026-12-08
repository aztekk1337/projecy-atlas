# ATLAS DISCORD — Crimson Intelligence Network

ATLAS DISCORD publishes official Oracle forecasts before their targets close and posts a result when the collector verifies the exact Coinbase candle. Unverifiable targets are identified separately. Forecast and result messages carry the same prediction ID, source and target timestamps, prices, direction probability, and model version. The daily UTC digest includes trailing 24-hour, trailing 7-day, and lifetime accuracy by asset.

Kalshi alerts cover a new active contract and moves of at least ten percentage points in the live YES midpoint, with a five-minute cooldown for moves. BLOODHUNT alerts cover simulated orders and feed health from the existing **public scheduled** paper ledger. Connection alerts are debounced. Streamlit continues to show second-by-second prices. The optional Discord commands are read-only and return private replies in the configured server.

## 1. Create the webhook

1. On Discord, create a separate text channel such as **#atlas-intelligence** and set its visibility to the intended audience.
2. In that channel, open **Edit Channel → Integrations → Webhooks → New Webhook**. Name it **ATLAS DISCORD**. You can set its avatar from your own Crimson Protocol assets.
3. Choose **Copy Webhook URL**. Add it as the server secret `ATLAS_DISCORD_WEBHOOK_URL` **on the collector only**. Treat the full URL as a password. Avoid entering it in chat, shell command arguments, source files, or screenshots.
4. Keep the Coinbase authorization setting on the collector. To include Kalshi alerts, put `ATLAS_KALSHI_AUTHORIZED=true`, `ATLAS_KALSHI_KEY_ID` and `ATLAS_KALSHI_PRIVATE_KEY` in the collector secret store using the [Kalshi setup instructions](production.md#kalshi-secrets). A key configured only on Streamlit does not configure the separate collector.

## 2. Set persistent storage and start the collector

Run the always-on collector on an existing host, independently of whether someone has the dashboard open. Docker Compose supplies a named volume, **atlas-data**, mounted at `/var/lib/atlas` in the dashboard and collector. Load the webhook and market data settings from your server's secret manager and run:

```sh
docker compose --profile collector up -d --build
```

For JSONL, leave `ATLAS_ORACLE_DATABASE_URL` unset. Set `ATLAS_ORACLE_DATA_DIR` to the persistent mount path when running outside Compose. The worker command is `python -m oracle_collector`. Configure the dashboard and worker with the same directory on the same local filesystem. Storage requires POSIX locks. Keep the volume when updating or recreating the services, and back it up with filesystem snapshots or an offline copy after stopping the services. Avoid deleting the volume when bringing the stack down.

An existing `ATLAS_ORACLE_DATABASE_URL` selects PostgreSQL. For that mode, set `ATLAS_DISCORD_STATE_DIR` on a persistent volume for the outbox and its delivery receipts. Set `ATLAS_ORACLE_MANAGED_SCHEMA=true` when using the restricted PostgreSQL runtime role. The [production runbook](production.md) covers schema setup and backups. Keep the same PostgreSQL and Discord state volume across restarts.

Streamlit Community Cloud does not provide a shared durable mount with a separate worker. For official forecasts and history in both services, either run the dashboard and JSONL collector together on an existing always-on host, or use shared PostgreSQL and keep the Discord outbox on the worker's durable volume. A dashboard with neither ledger configured keeps displaying **Unrecorded forecast**. It does not send those estimates to Discord. A locally mounted disk on a hosted worker can support the worker and bot on that host, but it is not shared with a Streamlit Cloud dashboard.

On first activation the publisher checks the preceding minute, then publishes each new official forecast and outcome. After a restart it picks up from its durable cursor and outbox. Delivery retries honor Discord's rate limits and use backoff for known pre-send connection failures. If a timeout, server error, or process crash leaves receipt uncertain, Atlas records it as `uncertain` and avoids automatic reposts. Inspect `discord-delivery.jsonl` and look up the event ID in the channel before considering a manual replay. A `sent` receipt is never replayed. The application never enables Discord mentions from market data.

## 3. Optional slash commands

1. In the [Discord Developer Portal](https://discord.com/developers/applications), create an application named **ATLAS DISCORD**. In **Bot**, create or reset the token. Leave privileged intents disabled.
2. In **Installation**, select **Guild Install**. Include the `bot` and `applications.commands` scopes. Install the application in the intended server using its install link. The bot needs no administrator permissions or access to user messages.
3. Enable Discord **User Settings → Advanced → Developer Mode**. Right-click the server and select **Copy Server ID**. Store it as `ATLAS_DISCORD_GUILD_ID` and put the bot token into the worker host's secret store as `ATLAS_DISCORD_BOT_TOKEN`.
4. For Compose, start the optional bot:

```sh
docker compose --profile collector --profile discord-bot up -d --build
```

Outside Compose, install `requirements-discord.txt` and run `python -m atlas_discord_bot` with the same ledger and Discord state configuration as the collector. Provide `ATLAS_DISCORD_STATE_DIR` when using PostgreSQL. The bot registers `/oracle`, `/accuracy`, `/kalshi`, `/bloodhunt`, `/status`, and `/history` in that guild only. The webhook publisher can run without a bot token.

## Verification

Start the collector and keep the dashboard closed. Check for **Official Oracle prediction** and confirm one **Oracle result** with the same ID after its target closes. Check `/history` and `/status` if the optional bot is enabled. Restart the collector with the same volume and confirm records persist and sent event IDs do not post again.
