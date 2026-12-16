# Atlas continuity and research gates

## Pick the runtime before changing storage

- Streamlit Community Cloud is a dashboard host that hibernates after 12 hours
  without traffic. A Python thread inside it is not a continuously running worker.
  Do not use browser pings to keep it awake. [Streamlit documentation](https://docs.streamlit.io/deploy/streamlit-community-cloud/manage-your-app)
- GitHub Actions is useful for tests, offline evaluation, and permitted best-effort
  jobs. Scheduled executions can be delayed or dropped; they cannot guarantee a
  seconds-wide forecast checkpoint. Never put private ledger records on a public
  repository or in public workflow artifacts. [GitHub documentation](https://docs.github.com/en/actions/how-tos/troubleshoot-workflows)
- The existing same-host Docker Compose configuration can keep a dashboard and
  collector running with a named persistent volume and no PostgreSQL. Keep it
  private behind a trusted access layer; Compose binds its web port to loopback.
  A remote Streamlit instance cannot read this local volume. An already-owned
  machine that stays on is the no-new-hosting-bill route, not a guarantee against
  sleep, power loss or connectivity interruptions.

## Move existing Oracle history without changing the source

1. Keep the current database, exports and configuration intact. Review feed
   permissions and storage terms. Keep all data-source flags off unless already
   authorized for the intended storage, analysis and audience. See the [Kalshi
   developer agreement](https://kalshi-public-docs.s3.amazonaws.com/Kalshi-Developer-Agreement.pdf)
   and applicable benchmark permissions. Test with synthetic or appropriately
   licensed inputs until those permissions are confirmed.
2. If Prisma is capped, wait for the reset or use its one-time restore only after
   preparing the backup and quieting writers. Don't spend the restore window while
   setting up a host. Keep the existing encrypted configuration available for
   rollback; do not paste any credential into chat, shell history, or GitHub.
3. Stop existing Atlas writers for the final cutover snapshot. On a trusted
   machine inject the connection string into the environment with the deployment's
   secret manager. For a separate private backup location, create a mode-0700
   parent, then run:

   ```sh
   python -m oracle_export --export-to /path/to/private-parent
   python -m oracle_export --verify /path/to/private-parent/oracle-SNAPSHOT
   ```

   This reads Oracle tables in one consistent, read-only snapshot and emits JSONL
   files with record counts and SHA-256 hashes. Nothing is written to Prisma.
   Keep one untouched verified copy. A separate FOMO store (its JSON checkpoint for new accounts, or an existing legacy
   SQLite checkpoint), Discord delivery state, and other research files are not included;
   preserve or explicitly exclude them separately. Never point two machines at
   separate copies and treat them as one authoritative ledger.
4. Place a verified *working copy* on the new private persistent volume. Start one
   collector on the same host as the dashboard, with its data directory set and
   `ATLAS_ORACLE_DATABASE_URL` unset for both services. Keep data-source settings
   unchanged until approved. Don't reuse an ephemeral Streamlit path. Compare
   old counts and final timestamps before opening the new dashboard. A snapshot
   checksum will naturally change after the collector appends to the working copy.
   Don't publish this volume, serve it as static assets, or copy it into an image.
5. Restart the host/container and confirm the previous records remain. Check the
   collector heartbeat, feed freshness, closed-window coverage, one timely
   immutable forecast and one finalized official settlement where permitted.
   Rehearse restarts, drops, clock skew, SQL outage, invalid quotes, disk-full,
   and stale feeds with fixtures first. Review a full day of host evidence,
   including overnight. Record missing windows as missing, not incorrect
   forecasts or retrospective picks. If rollback is needed, stop the new worker
   first and preserve the new segment separately; don't silently merge histories.

### SQL-free Compose profile

On the selected host, keep one verified copy of your prior history, then stage
a private working directory (accessible to the Atlas container user, UID 10001).
Bring over the FOMO checkpoint too if one exists. After stopping all writers,
migrate a staged SQLite FOMO checkpoint in that directory with
`python -m atlas_fomo_worker --migrate-sqlite /path/to/working-dir --writers-stopped`.
If the FOMO account uses a separate PostgreSQL database, this SQLite converter
does not migrate it; preserve that state and do not silently start a new account.

Then, intentionally point Compose at the prepared directory:

```sh
export ATLAS_SQL_FREE_DATA_DIR=/absolute/path/to/private-working-dir
docker compose -f compose.yaml -f compose.sql-free.yaml --profile collector --profile fomo up -d --build
```

The overlay explicitly clears both SQL URLs. The dashboard is a read-only client
of the two workers, the directory is required and is never auto-created by
Compose, and FOMO simulated entries/learning start off unless explicitly enabled
for this deployment. Existing authorized feed flags still apply. Test with
synthetic data before using market feeds. This is not a way to keep Streamlit
Community Cloud awake; run the profile only on an already available always-on
host and keep the default loopback-only dashboard binding.


### Temporary SQL-free Streamlit test mode (not durable)

The standalone Streamlit dashboard entry point defaults to temporary files for
this hosted release when all workers are embedded and FOMO has no dedicated
PostgreSQL account. Docker and external-worker deployments retain their prior
storage defaults. Override with `ATLAS_TEMPORARY_FILE_MODE = "false"` in
Streamlit Secrets or the environment to disable the hosted default.
Leave the original database credentials in place for rollback/export. The
embedded Oracle worker and dashboard share a fresh, private, process-local
JSONL directory; it cannot show the previous Prisma history. New records can
vanish on restart. Use only with one embedded worker and no external Oracle or
FOMO worker using the same account. An existing on-disk SQLite FOMO account is
copied read-only on first start, while a separate remote PostgreSQL FOMO
account fails closed and still needs an explicit migration. Set the flag to false
and restart to return Oracle to its prior configured ledger; the temporary
records are not merged automatically. Do not enable any new feed or publication
flags as part of this storage change.


## Research order

1. **Data quality and timing.** For each asset, inventory forecast, quote and
   outcome sources; preserve arrival time, source time, exact contract identity
   and official target. Confirm no future quote, model update or result crosses
   the forecast cutoff. Establish a coverage denominator from eligible windows.
2. **Baselines.** Start with the same-time, uncrossed bid/ask midpoint, an
   earlier-only empirical base rate, and a reference-price/target rule. Match
   samples before comparing any candidate. Report direction accuracy separately
   from probability quality and never use simulated fills as outcomes.
3. **Features.** Test distance to strike scaled by short-horizon volatility, then
   momentum and mean reversion, then spread/depth and signed volume if licensed.
   Add each family in isolation with freshness limits and an ablation. Large
   prints aren't evidence of a specific trader's intent.
4. **Modeling and calibration.** Compare simple logistic and volatility-based
   baselines before trees or ensembles. Fit on contiguous earlier windows, tune
   and calibrate on separate subsequent windows, and lock the final holdout.
   Keep features, calibration and evaluation isolated across overlapping
   contracts. Stratify by asset, horizon, liquidity and regime.
5. **Release gates.** Use paired Brier score and log loss with time-block
   uncertainty, calibration/reliability, sample count, coverage and stale/missed
   windows. Advance only after out-of-sample improvement and enough coverage. See
   [Gneiting and Raftery on proper scoring](https://sites.stat.washington.edu/raftery/Research/PDF/Gneiting2007jasa.pdf).
   Paper fills, if tested, use fresh executable sides, fees and slippage. Keep
   experiments in shadow until independently verified. No credential or live
   order is required to run this checklist.
