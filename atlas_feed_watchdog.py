"""Atlas-only reference feed liveness watchdog. No trading or network on import."""
from dataclasses import dataclass
from threading import RLock
import math
import random
import time

ORDERED_REFERENCE_RECOVERY = 1
PRIMARY = "cfbenchmarks_value"
FAST = "cfbenchmarks_value_5hz"

@dataclass(frozen=True)
class Recovery:
    channel: str
    reason: str
    action: str  # resubscribe or reconnect
    indices: tuple = ()

class ReferenceWatchdog:
    """Check independently of incoming reference frames; call on socket owner thread.

    Uses monotonic time for retry/grace periods and wall time only for source age.
    Do not change Oracle's existing 3-second freshness gate.
    """
    def __init__(self, grace=15., stall=8., base_retry=15., max_retry=180.,
                 jitter=lambda: random.uniform(0., 2.)):
        if not (0 < stall <= grace and 0 < base_retry <= max_retry):
            raise ValueError("Invalid watchdog intervals")
        self.grace, self.stall = grace, stall
        self.base_retry, self.max_retry = base_retry, max_retry
        self.jitter = jitter
        self.lock = RLock()
        self.state = {}

    def poll(self, ref, now=None, monotonic=None):
        now = time.time() if now is None else now
        mono = time.monotonic() if monotonic is None else monotonic
        with ref.lock, self.lock:
            for channel in ref.channels:
                state = self.state.setdefault(channel, {
                    "generation": None, "since": mono, "attempts": 0,
                    "recoveries": 0, "next_retry": mono, "reason": "Starting",
                    "last_recovery": None, "healthy_since": None})
                retirement = getattr(ref, "retiring", {}).get(channel)
                if retirement:
                    command, _ = retirement
                    if state.get("retire_command") != command:
                        state.update(retire_command=command, retire_since=mono)
                    if mono - state["retire_since"] >= 10:
                        state.update(reason="Missing unsubscribe acknowledgement", healthy_since=None)
                        return Recovery(channel, state["reason"], "reconnect", ())
                    state.update(reason="Waiting for unsubscribe acknowledgement", healthy_since=None)
                    continue
                state.pop("retire_command", None)
                sids = tuple(sorted(sid for sid, kind in ref.sids.items() if kind == channel))
                generation = (ref.requested.get(channel), sids)
                if state["generation"] != generation:
                    state.update(generation=generation, since=mono, healthy_since=None)
                # Explicit rejection is not a transient stale-feed event.
                # Let an operator resolve entitlement/invalid/rate-limited commands.
                if channel in ref.errors:
                    state.update(reason="Subscription error; check entitlement or rate limits",
                                 healthy_since=None)
                    continue
                available = ref.available.get(channel)
                seen = {index for index in ref.indices if ref.ticks.get((channel, index))}
                expected = set(ref.indices) if available is None else set(ref.indices) & set(available)
                expected |= seen
                missing = []
                for index in sorted(expected):
                    ticks = ref.ticks.get((channel, index))
                    tick = ticks[-1] if ticks else None
                    if not tick or not self.fresh(tick, now, self.stall):
                        missing.append(index)
                if available is not None and not expected:
                    state.update(reason="No requested index advertised", healthy_since=None)
                    continue
                if len(sids) == 1 and not missing:
                    if state["healthy_since"] is None:
                        state["healthy_since"] = mono
                    if mono - state["healthy_since"] >= 60:
                        state.update(attempts=0, next_retry=mono)
                    state["reason"] = "Receiving reference updates"
                    continue
                state["healthy_since"] = None
                reason = ("Missing subscription acknowledgement" if not sids else
                          "Multiple subscription IDs" if len(sids) != 1 else
                          "Missing or stale reference observations")
                state["reason"] = reason
                if mono - state["since"] < self.grace or mono < state["next_retry"]:
                    continue
                delay = min(self.max_retry, self.base_retry * 2 ** min(state["attempts"], 12))
                state.update(attempts=state["attempts"] + 1,
                             recoveries=state["recoveries"] + 1,
                             next_retry=mono + delay + max(0., self.jitter()),
                             last_recovery=now)
                return Recovery(channel, reason, "reconnect" if channel == PRIMARY and len(sids) != 1
                                else "resubscribe",
                                tuple(missing))
        return None

    @staticmethod
    def fresh(tick, now, limit=3.):
        try:
            source = tick["source_ms"]
            receipt = tick["received"]
            if type(source) is not int or not math.isfinite(receipt):
                return False
            return 0 <= now - source / 1000 <= limit and 0 <= now - receipt <= limit
        except (TypeError, KeyError, ValueError, OverflowError):
            return False

    def diagnostics(self, channel):
        with self.lock:
            s = self.state.get(channel, {})
            return {"Watchdog status": s.get("reason", "Not started"),
                    "Recovery attempts": s.get("recoveries", 0),
                    "Last recovery epoch": s.get("last_recovery")}

def resubscribe_reference(ref, action, send, now):
    """Retire only the affected reference SID. Use Atlas's existing subscribe parser.

    Run on the same socket owner thread as ReferenceSubscriptions.apply().
    A send failure propagates to the normal socket reconnect handler.
    """
    if action.action != "resubscribe":
        raise ValueError("Expected scoped recovery")
    channel = action.channel
    with ref.lock:
        sids = [sid for sid, kind in ref.sids.items() if kind == channel]
        retiring = ref.__dict__.setdefault("retiring", {})
        if channel in retiring:
            return
        if sids:
            retire_id = send("unsubscribe", {"sids": sids})
            retiring[channel] = (retire_id, set(sids))
            ref.requested[channel] = now
        for sid in sids:
            ref.sids.pop(sid, None)
            ref.seq.pop(sid, None)
        for key, value in list(ref.pending.items()):
            if value[0] == channel:
                ref.pending.pop(key, None)
                ref.superseded.append(key)
        ref.available.pop(channel, None)
        ref.errors.pop(channel, None)
        for key in list(ref.ticks):
            if key[0] == channel:
                del ref.ticks[key]
        if not sids:
            ref.subscribe(channel, send, now)


def queue_runtime_health(publisher, now):
    """Queue startup and hourly status before forecast archive reads.

    Existing durable Outbox deduplicates hourly event IDs across restarts.
    This is a publisher heartbeat, not proof that market feeds are healthy.
    """
    hour = now.strftime("%Y-%m-%dT%H")
    if not getattr(publisher, "_atlas_startup_queued", False):
        publisher.notify("atlas-startup:" + hour, "Atlas · publisher started",
                         "Notification worker started. Feed and forecast status are separate.",
                         0x9B193D, now)
        publisher._atlas_startup_queued = True
    if getattr(publisher, "_atlas_heartbeat_hour", None) != hour:
        publisher.notify("atlas-heartbeat:" + hour, "Atlas · hourly publisher heartbeat",
                         "Notification worker running. This does not certify feed freshness.",
                         0x9B193D, now)
        publisher._atlas_heartbeat_hour = hour
