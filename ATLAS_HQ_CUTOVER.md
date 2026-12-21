# Atlas HQ cutover (staged, not a live deployment)

Target: Aztekk Digital's owner-only /admin/atlas/ becomes the dashboard. Keep the current Streamlit app open and unmodified until a side-by-side comparison and restore test pass. A frontend alone cannot run or secure the Atlas engine.

## Backend host and data

- Run the existing Python services on an always-on Linux host with a private persistent volume. The existing Docker/Compose dashboard, FOMO worker, Oracle collector, and optional Discord worker can move with their current code. Keep the old dashboard available for comparison; do not enable the new writers or Discord before handover.
- The new `python -m atlas_hq_api` read service is a loopback-only first interface for the native HQ frontend. It needs the existing authorized Kalshi/CF Benchmarks credentials and a new separate random `ATLAS_HQ_SERVICE_TOKEN`. Keep credentials in the host/Worker secret stores. The HQ Worker will be the only web caller; a private HTTPS origin or authenticated tunnel is still required. The browser must never receive that token or market API keys.
- It is a first API, not feature parity: `GET /v1/status`, `GET /v1/oracle?asset=BTC` (BTC, ETH, SOL, XRP). Preserves official term and freshness checks, existing experimental estimator and BTC REST failover. The REST path does not estimate in the final minute without the official WebSocket window. No writes, trade endpoints, clients, or Discord are exposed.
- Inventory and back up existing state **before moving it**. Preserve any accessible Oracle JSONL/export, confirmed outcomes, Discord dedupe/outbox, and FOMO checkpoint and fills. Copy into a new private volume and run the existing backup/restore checks. Never overwrite the original or boot a new empty state as if it were migrated. Existing Prisma data is separate; export only with authorized access. Streamlit temporary files and tab-only paper positions may be unrecoverable unless explicitly exported before the original process/session is lost. Do not promise those records moved.
- Once an origin is available, add server-to-server auth and deploy the HQ connection in a staging configuration. Verify signed-out page/data rejection, cache headers, invalid origin token, and missing/expired snapshot behavior without exposing source secrets.

## Feature-parity gates

| Surface | Required before switching off the old host |
| --- | --- |
| Oracle | Tabs and UTC contract identity match, estimate/confirmed/reversal separation, WebSocket/REST stale behavior, recorded data and settlement compare on same contract IDs |
| Finance | Existing series and quotes; no unsupported estimates or displayed live timestamps for delayed data |
| FOMO | Same paper balance, positions, fills, settings, learner history and scan revision; one supervised writer, no real trade routes |
| Paper tools | Independently verify legacy, shared, and tab-only balances and reset boundaries; no live order controls |
| History and alerts | Compare snapshots/export counts, check verified results, deduplication and alerts in an isolated test destination before handing over |
| Cutover | Switch only after comparison; confirm scanning with all tabs closed, verify host reboot and persistent-volume recovery, and retain old service as rollback |

This patch does not provision a host, deploy the HQ connector, reconfigure live services, transfer account state, or retire Streamlit Cloud.

## No-card staging target: Render Free

The draft includes a Render Free web-service Blueprint for the lightweight Oracle API only. It creates no database, paid disk, background-worker service, or keepalive. Render ingress is HTTPS; /healthz reveals no market data, and all Oracle routes require the separate bearer secret. Set credentials in Render's secret form, never in the repo or chat. Before creating, verify the chosen instance is Free and no payment method is requested. Turn off the setup if billing verification requires a card. Do not use the free host's ephemeral disk for Atlas's original history or paper balances, and do not retire Streamlit to start a new empty account.

Documented constraint: the Free service can sleep after 15 minutes without inbound traffic. It wakes on the next real request and can take about a minute. Treat wake-up and absent data as unavailable, not live; do not use automated pings to keep it awake. Authenticated market access and live model parity require an actual deployment test. The Blueprint's branch is intentionally the migration branch for staging; change deliberately at cutover.
