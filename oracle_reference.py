"""CF Benchmarks subscriptions carried by the existing Kalshi market socket."""

from collections import defaultdict, deque
import json
from threading import RLock

ORDERED_REFERENCE_RECOVERY = 1
CHANNEL = "cfbenchmarks_value"
FAST = "cfbenchmarks_value_5hz"


class ReferenceSubscriptions:
    def __init__(self, indices, fast=False):
        self.indices = tuple(indices)
        self.channels = (CHANNEL, FAST) if fast else (CHANNEL,)
        self.lock = RLock()
        self.reset()

    def reset(self):
        with self.lock:
            self.pending, self.sids, self.seq, self.available, self.errors = {}, {}, {}, {}, {}
            self.requested = {}
            self.retiring = {}
            self.sequence_recoveries = defaultdict(int)
            self.superseded = deque(maxlen=64)
            self.ticks = defaultdict(lambda: deque(maxlen=960))

    def start(self, send, now):
        self.reset()
        for channel in self.channels:
            self.subscribe(channel, send, now)

    def subscribe(self, channel, send, now):
        with self.lock:
            self.pending[send("subscribe", {"channels": [channel], "index_ids": list(self.indices)})] = (channel, True)
            self.requested[channel] = now

    def apply(self, message, send, now):
        """Return whether this frame belongs to a reference subscription."""
        from market_streams import decimal

        kind = message.get("type")
        payload = message.get("msg", {})
        if not isinstance(payload, dict):
            return False
        sid = message.get("sid", payload.get("sid"))
        if not isinstance(sid, int):
            sid = None
        with self.lock:
            retiring = self.__dict__.setdefault("retiring", {})
            channel = self.sids.get(sid)
            command_id = message.get("id")
            pending = self.pending.get(command_id) if isinstance(command_id, int) else None
            if type(command_id) is int and command_id in self.superseded:
                if kind == "subscribed" and sid is not None and sid not in self.sids:
                    send("unsubscribe", {"sids": [sid]})
                return True
            if kind == "error" and any(command_id == item[0] for item in retiring.values()):
                from market_streams import RecoverStream

                raise RecoverStream("Reference unsubscribe rejected")
            if kind == "error" and (pending or channel):
                if pending:
                    channel, _ = self.pending.pop(command_id)
                detail = str(payload.get("msg", payload.get("message", ""))).lower()
                denied = any(word in detail for word in ("unauthor", "forbidden", "entitle", "permission", "access denied", "not authorized"))
                code = payload.get("code")
                self.errors[channel] = ("Access denied" if denied else
                                        "Index subscription missing" if code == 24 else "Subscription rejected",
                                        code if type(code) is int else None)
                return True
            if kind == "unsubscribed" and sid is not None:
                for retiring_channel, (retire_command, remaining) in tuple(retiring.items()):
                    if sid not in remaining or (command_id is not None and command_id != retire_command):
                        continue
                    remaining.remove(sid)
                    if not remaining:
                        retiring.pop(retiring_channel, None)
                        self.subscribe(retiring_channel, send, now)
                    return True
            if kind == "unsubscribed" and channel is None:
                return False
            subscribed = payload.get("channel")
            if kind == "subscribed" and subscribed in self.channels and sid is not None:
                self.sids[sid] = subscribed
                if pending:
                    self.pending.pop(command_id, None)
                self.pending[send("update_subscription", {"sid": sid, "action": "indexlist"})] = (subscribed, False)
                return True
            is_index_list = kind in tuple(item + "_indexlist" for item in self.channels)
            if not is_index_list and kind not in self.channels:
                return False
            active = kind.removesuffix("_indexlist") if is_index_list else kind
            if channel != active:
                # An index-list response without sequence metadata can still
                # answer the pending diagnostic request, but cannot advance a SID.
                if not (is_index_list and sid is None and pending == (active, False)):
                    return True
            else:
                sequence = message.get("seq")
                old = self.seq.get(sid)
                if type(sequence) is not int or (old is not None and sequence != old + 1):
                    self.sequence_recoveries[active] += 1
                    from atlas_feed_watchdog import Recovery, resubscribe_reference

                    resubscribe_reference(self, Recovery(active, "Reference sequence gap", "resubscribe"),
                                          send, now)
                    return True
                self.seq[sid] = sequence
            if is_index_list:
                ids = payload.get("index_ids")
                if isinstance(ids, list):
                    self.available[active] = {item for item in ids if isinstance(item, str)}
                if pending == (active, False):
                    self.pending.pop(command_id, None)
                return True
            index = payload.get("index_id")
            if index not in self.indices:
                return True
            if kind == FAST:
                value, source = decimal(payload.get("value_usd")), payload.get("source_ts_ms")
            else:
                try:
                    raw = json.loads(payload.get("data", "{}"))
                except (TypeError, ValueError):
                    return True
                if not isinstance(raw, dict) or raw.get("id") != index or raw.get("type") != "value":
                    return True
                value, source = decimal(raw.get("value")), raw.get("time")
            if value is None or value <= 0 or type(source) is not int or not 0 <= now - source / 1000 <= 30:
                return True
            samples = self.ticks[kind, index]
            if not samples or source > samples[-1]["source_ms"]:
                samples.append({"price": float(value), "source_ms": source, "received": now,
                                "window": payload.get("last_60s_windowed_average_15min") if kind == CHANNEL else None})
            return True

    def view(self, index, now):
        return self._view(index, now, 360)

    def chart_view(self, index, now):
        return self._view(index, now, 960)

    def _view(self, index, now, limit):
        with self.lock:
            values = self.ticks.get((CHANNEL, index))
            from atlas_feed_watchdog import ReferenceWatchdog
            if values and ReferenceWatchdog.fresh(values[-1], now.timestamp()):
                return list(values)[-limit:]
            return []

    def diagnostics(self, index, now, connected, socket_error):
        with self.lock:
            rows = []
            for channel in self.channels:
                samples = self.ticks.get((channel, index), ())
                latest = samples[-1] if samples else None
                age = round(now - latest["source_ms"] / 1000, 3) if latest else None
                error = self.errors.get(channel)
                if not connected:
                    label = "Authentication denied" if socket_error in ("HTTP 401", "HTTP 403") else "Socket disconnected"
                elif error:
                    label = error[0]
                elif index in self.available.get(channel, ()) or latest:
                    label = "Waiting for index ticks" if age is None else "Live" if 0 <= age <= 3 else "Stale data"
                elif channel in self.available:
                    label = "Index not offered by channel"
                elif channel in self.sids.values():
                    label = "Awaiting index list"
                elif channel in getattr(self, "retiring", {}):
                    label = "Awaiting unsubscribe acknowledgement"
                elif channel in self.requested and now - self.requested[channel] >= 10:
                    label = "Subscription acknowledgement timed out"
                else:
                    label = "Awaiting subscription acknowledgement"
                recent = [tick for tick in samples if 0 <= now - tick["received"] <= 10]
                latency = round((latest["received"] - latest["source_ms"] / 1000) * 1000, 1) if latest else None
                rows.append({"Channel": channel, "Index": index, "Status": label,
                             "Latest source age (s)": age, "Latest receipt lag (ms)": latency,
                             "Ticks in last 10s": len(recent), "Sequence recoveries": self.sequence_recoveries[channel],
                             "Error code": error[1] if error else None})
            return rows
