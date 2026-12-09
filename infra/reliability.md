# Atlas reliability release

The reference watchdog runs on the socket owner thread. It detects missing acknowledgements and missing or stale observations even when the WebSocket stays open. It retries the affected acknowledged channel with backoff. A missing primary acknowledgement reconnects the socket. An optional 5 Hz subscription can recover independently. Explicit access denials require an operator check. Forecast status still requires the existing three-second freshness limit on both source and receipt timestamps.

Socket, discovery, collector, contract and Discord workers recover from unexpected thread exits. Process-level supervision is available through the local launcher or the existing Compose restart policy. The publisher queues a startup notification and hourly heartbeats. Durable outbox keys prevent repeats within the same hour. Browser-only temporary notifications lose their delivery state on process restart.

## Run on existing hardware

Follow [production activation](production-activation.md) to configure the authorized Kalshi feed and Discord webhook. Use a private persistent volume on existing hardware. Leave the SQL DSN unset. On Linux, from the checkout:

```sh
python atlas_local_reliability.py --check --data-dir /path/to/private/atlas
python atlas_local_reliability.py --run --data-dir /path/to/private/atlas
```

The launcher and collector Compose profile enable `ATLAS_RELIABILITY_SOAK=true` by default. Set it explicitly in other deployments. The monitor starts only when it has access to the existing authorized socket and a configured data directory. Streamlit Community Cloud's temporary storage cannot guarantee an uninterrupted durable run. Set `ATLAS_CFBENCHMARKS_5HZ_AUTHORIZED=true` only if the existing entitlement permits it. The soak samples live quote and reference status, forecast coverage, CF receipt latency, socket reconnects, scoped recoveries, and Linux process RSS. A summary is committed only after an uninterrupted 24-hour window. An interrupted run leaves raw JSONL and starts a new window. The monitor does not validate forecast accuracy or measure browser rendering latency.

## Private backups

Stop all writers before each backup, including the dashboard if it writes forecasts, and choose a destination on a private encrypted volume you control. The backup creates a mode-0600 archive containing JSONL and completed soak summaries. The archive itself is compressed and relies on the destination for encryption at rest. The command does not copy server secrets or follow symbolic links.

```sh
python -m atlas_jsonl_backup /path/to/private/atlas /path/to/private/backups --writers-stopped
```

Restore into a separate private directory first. Check the forecasts, settlements, Discord outbox and receipts before switching the collector. Keep the existing state if deployment rolls back.

## Acceptance checks

- On the credentialed host, run `python -m oracle_admin check-reference --seconds 30` and inspect both feeds in System Health. Use the scope and socket recovery counters as separate evidence.
- Confirm receipt of the startup diagnostic or run `python atlas_local_reliability.py --discord-test` once from the authorized host. Record its message ID. No webhook should appear in command arguments or logs.
- From the local ledger, verify a real immutable prediction ID, official settlement and both Discord receipts. Export verified records and run `python atlas_probability_audit.py /path/to/verified-forecasts.csv`.
- After a full window, record the summary's availability, coverage, latency, recovery counts and RSS. Inspect raw gaps and restarts before treating the fractions as production availability.
- Compare the dashboard's build commit with the deployment source. In a Git checkout the label uses the actual checkout HEAD. Packaged builds without Git metadata use the injected build SHA.

## Evidence for this patch

The supplied guarded installer initially stopped because the listed test module was absent. Replacement tests were written before repeating a successful dry-run and applying the patch. Local socket acceptance uses a real loopback WebSocket and fixture data, including a silent primary subscription and a stalled 5 Hz subscription. The test confirms reconnect and independent channel recovery. A short fixture soak and a private backup/restore test exercise the reporting and storage mechanics. They do not certify production or an exchange entitlement.

The Streamlit application served branch `main` and displayed `dd035be` in its pre-release build footer. Kalshi quotes were live during inspection, while the forecast waited for a fresh CF index observation. The updated code was prepared for review. No 24-hour production summary was available and no real persisted forecasts were available to pair with finalized outcomes. The local diagnostic could not send to Discord because the workspace had no configured webhook.
