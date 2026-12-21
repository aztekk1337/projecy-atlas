"""Preserve already verified observations across short interruptions in the UI."""

from atlas_feed_watchdog import ReferenceWatchdog


def reference_tail(cache, index, incoming, now):
    """Only bridge a reconnect after the current socket supplies a fresh tick.

    Preserve source/receipt times and missing intervals. The model still rejects
    real gaps and still requires its full volatility and settlement evidence.
    """
    at = now.timestamp()

    def eligible(tick):
        return at - 90 <= tick["source_ms"] / 1000 <= tick["received"] <= at

    fresh = [tick for tick in incoming if eligible(tick)]
    if not fresh or not ReferenceWatchdog.fresh(fresh[-1], at):
        return []
    # A clock rollback or a parallel source must not use a later cached tick.
    latest = fresh[-1]["source_ms"]
    merged = {tick["source_ms"]: tick for tick in cache.get(index, ())
              if eligible(tick) and tick["source_ms"] <= latest}
    merged.update((tick["source_ms"], tick) for tick in fresh)
    tail = [merged[stamp] for stamp in sorted(merged)][-96:]
    cache[index] = tail
    return tail
