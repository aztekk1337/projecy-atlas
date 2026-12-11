# Oracle Leviathan

Leviathan is optional shadow research. Set `ATLAS_LEVIATHAN_SHADOW=true` on the Atlas dashboard and collector where the existing licenses permit these calculations. It reuses the configured Kalshi socket and the existing Coinbase Exchange socket. Existing Coinbase authorization is required. An optional separate Kraken public trade socket starts only with `ATLAS_KRAKEN_AUTHORIZED=true` and the shadow flag. Verify entitlement and intended display rights before enabling either spot source. No new exchange connection is required for Kalshi-only use.

## Measurements

- Coinbase Exchange match messages carry maker side, which is inverted. Historical last-match messages are skipped. Kraken v2 provides the taker side. Kraken batch rows are processed separately. Kalshi uses taker outcome side, contracts as volume, and YES-equivalent VWAP. USD trade notional uses the price on the actual aggressor side.
- Per-source windows span 1, 5, 15, 30, 60, 180, 300 and 900 seconds. Outputs include buy/sell flow, rolling cumulative delta, imbalance, VWAP, trade intensity and short recent-volume acceleration. Startup and truncation shrink coverage. When no trade is fresh enough, Atlas reports that condition even if the exchange socket is connected. Source times must precede receipt by at most three seconds and receipt must precede a decision reading.
- A large print exceeds the observed 99th percentile of a rolling, bounded 512-print sample, with at least 100 trailing trades from earlier seconds. Thresholds are local to asset, exchange, and contract. The panel groups counts and signed size across recent prints without attributing them to participants. It reports pressure agreement between authorized spot feeds as observation only.
- Displayed depth changes are separate from prints. Five-level depth and spread changes compare fresh snapshots five to ten seconds apart. Loss of displayed size can reflect cancellation, execution or another book change. This design does not infer cancellation intensity.
- Absorption uses a fixed research heuristic: five-second volume at least twice the preceding window, absolute trade-volume imbalance of at least 60%, and flat or opposed price movement. It does not identify a participant or serve as a forecast. The follow-up adds 60-second executed-volume profiles and a distinct experimental exhaustion rule. Liquidity-adjusted thresholds still require independent research.

## Storage, validation and alerts

Enabling existing authorized Quant or Reversal recording on a persistent collector attaches versioned fresh Kalshi aggregates to new private checkpoint or reversal rows. Raw trade IDs are not retained in these archives. Scheduled public GitHub research state does not publish these metrics. No paid SQL or real orders are used.

In the existing offline `oracle_adaptive_report`, the settlement study compares matched regularized baselines and volume, depth/flow, large-print and combined feature variants. The existing reversal evaluator compares motion/flow and Leviathan inputs on the same chronological cohort at 5, 10, 15, 30 and 60 seconds. No model weights change in the live GUI. Spot ingestion remains a live observation until a licensed aligned replay archive supports validation.  Confirmed reversal Discord notifications still come from the existing Radar publisher.

Set `ATLAS_LEVIATHAN_DISCORD_AUTHORIZED=true` to allow Kalshi large print, volume spike and heuristic absorption messages through the existing collector's durable outbox, only where redistribution is permitted. Alerts deduplicate event IDs and use a per-asset cooldown. Spot alerts and verified real delivery are outside this release.

The local 24,000-entry synthetic tape used about 6.3 MB of traced Python allocations. A one-tape read measured 10.74 ms median and 11.73 ms p95 across 60 reads on the development host. These are local computation measurements, separate from exchange arrival or live GUI latency. No real archived settlement or reversal sample was available for scoring during development.

## Volume profiles and chart overlays

The profile shows the twelve busiest bands from up to sixty seconds of fresh, observed prints per source. Kalshi bands use YES-equivalent prices of one cent. Spot bands use an approximately five-basis-point step based on the latest included reference. The table reports units and observed coverage. Totals remain separate across exchanges.

The exhaustion heuristic requires directional price and aggressive pressure in the preceding five-second window, followed by a material decline in executed volume, a loss of aggressive pressure and little further movement in the original direction. It is a research indication and has no forecast weight.

Use **Show volume events on the reference chart** to add timestamp annotations for large Kalshi prints, volume spikes, absorption, divergence and exhaustion. Annotations never modify index prices. Events with no exact observed index bar are omitted, and state resets on contract rollover. Kalshi public book deltas supply net quantity, side and price, without identifying a cancellation reason. Retain net depth changes as observations rather than inferring executions or cancellations from those deltas.
