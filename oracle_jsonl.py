"""Append-only local Oracle ledger. Use a persistent filesystem with POSIX locks."""

from bisect import bisect_left, insort
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import fcntl
import json
import math
import os
from pathlib import Path
from threading import RLock


def _oracle_assets():
    # Keep JSONL helpers importable on the HQ host, which does not install pandas.
    from oracle_feed import ASSETS
    return ASSETS


def utc(value):
    stamp = datetime.fromisoformat(str(value))
    if stamp.tzinfo is None:
        raise ValueError("Oracle timestamps require an offset")
    return stamp.astimezone(timezone.utc)


def utc_now():
    return datetime.now(timezone.utc)


def prediction_id(asset, issued, target):
    return f"{asset}-{utc(issued):%Y%m%dT%H%M%SZ}-{utc(target):%Y%m%dT%H%M%SZ}"


class Journal:
    """Sequentially replay new lines under a lock shared by all local processes."""

    def __init__(self, path, timestamp_field=None):
        self.path = Path(path)
        self.lock = RLock()
        self.entries = {}
        self.keys = []
        self.offset = 0
        self.timestamp_field = timestamp_field
        self.timestamps = []

    def remember(self, item):
        key, data = item["id"], item["data"]
        if key not in self.entries:
            self.keys.append(key)
        if self.timestamp_field is not None:
            if key in self.entries:
                raise ValueError("Duplicate immutable journal entry")
            insort(self.timestamps, (utc(data[self.timestamp_field]), key))
        self.entries[key] = data

    def recent_keys(self, since):
        offset = bisect_left(self.timestamps, (utc(since), ""))
        return [item[1] for item in self.timestamps[offset:]]

    @contextmanager
    def open(self):
        with self.lock:
            descriptor = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(descriptor, "a+b") as stream:
                fcntl.flock(stream, fcntl.LOCK_EX)
                if os.fstat(stream.fileno()).st_size < self.offset:
                    self.entries.clear()
                    self.keys.clear()
                    self.timestamps.clear()
                    self.offset = 0
                stream.seek(self.offset)
                while line := stream.readline():
                    if not line.endswith(b"\n"):
                        # A process died mid-write. Keep only complete, committed records.
                        stream.truncate(self.offset)
                        os.fsync(stream.fileno())
                        stream.seek(self.offset)
                        break
                    item = json.loads(line)
                    self.remember(item)
                    self.offset = stream.tell()
                yield stream

    def append(self, stream, key, data):
        payload = json.dumps({"id": key, "data": data}, allow_nan=False, separators=(",", ":"),
                             default=lambda value: value.isoformat()).encode() + b"\n"
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
        self.offset = stream.tell()
        self.remember(json.loads(payload))

    def put(self, key, data, replace=False):
        with self.open() as stream:
            if not replace and key in self.entries:
                return False
            self.append(stream, key, data)
            return True

    def values(self):
        with self.open():
            return list(self.entries.values())


def dates(row):
    return {key: utc(value) if value is not None and key in
            ("issued_at", "target_at", "recorded_at", "resolved_at", "started_at", "heartbeat_at", "minute_at")
            else value for key, value in row.items()}


class JsonlForecastLog:
    def __init__(self, root):
        path = Path(root)
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.forecasts = Journal(path / "predictions.jsonl", "recorded_at")
        self.outcomes = Journal(path / "results.jsonl", "resolved_at")
        self.collection_failures = Journal(path / "failures.jsonl")
        self.workers = Journal(path / "workers.jsonl")

    def save(self, asset, model):
        issued, target = utc(model["at"]), utc(model["target"])
        key = prediction_id(asset, issued, target)
        with self.forecasts.open() as stream:
            existing = self.forecasts.entries.get(key)
            if existing:
                return dates(existing)
            now = utc_now()
            if not issued <= now < target:
                return None
            p, reference, price, baseline = (
                float(model[field]) for field in ("p_up", "reference", "predicted_usd", "base_rate_up")
            )
            if (asset not in _oracle_assets() or target != issued + timedelta(minutes=15)
                    or issued.second or issued.microsecond
                    or not all(map(math.isfinite, (p, reference, price, baseline)))
                    or not 0 <= p <= 1 or not 0 <= baseline <= 1 or min(reference, price) <= 0):
                raise ValueError("Invalid Oracle forecast")
            row = {"asset": asset, "issued_at": issued, "target_at": target, "recorded_at": now,
                   "model_version": str(model["version"]), "probability_up": p,
                   "reference_usd": reference, "predicted_usd": price, "base_rate_up": baseline}
            self.forecasts.append(stream, key, row)
            return row

    def history(self, asset, start=None):
        if start is not None:
            start = utc(start)
        with self.outcomes.open():
            outcomes = dict(self.outcomes.entries)
        rows = []
        with self.forecasts.open():
            for key, forecast in self.forecasts.entries.items():
                if forecast["asset"] != asset or (start and utc(forecast["issued_at"]) < start):
                    continue
                outcome = outcomes.get(key, {"resolved_at": None, "actual_usd": None, "reason": None})
                rows.append(dates({**forecast, **outcome}))
        return sorted(rows, key=lambda row: row["issued_at"])

    def changes(self, asset, since):
        with self.outcomes.open():
            changed = set(self.outcomes.recent_keys(since))
        with self.forecasts.open():
            changed.update(self.forecasts.recent_keys(since))
            forecasts = {key: self.forecasts.entries[key] for key in changed if key.startswith(asset + "-")}
        with self.outcomes.open():
            return sorted(
                (dates({**row, **self.outcomes.entries.get(key, {
                    "resolved_at": None, "actual_usd": None, "reason": None
                })}) for key, row in forecasts.items()), key=lambda row: row["issued_at"]
            )

    def due(self, asset, now):
        cutoff = utc(now).isoformat()
        with self.outcomes.open():
            settled = set(self.outcomes.entries)
        with self.forecasts.open():
            return [dates(row) for key, row in self.forecasts.entries.items()
                    if key not in settled and row["asset"] == asset and row["target_at"] <= cutoff]

    def settle(self, outcomes):
        with self.forecasts.open():
            known = {prediction_id(asset, issued, target) for asset, issued, target, *_ in outcomes
                     if prediction_id(asset, issued, target) in self.forecasts.entries}
        for asset, issued, target, resolved, actual, reason in outcomes:
            key = prediction_id(asset, issued, target)
            if (key not in known or utc(resolved) < utc(target) or (actual is None) == (reason is None)
                    or (actual is not None and (not math.isfinite(actual) or actual <= 0))):
                raise ValueError("Invalid Oracle outcome")
            self.outcomes.put(key, {"resolved_at": resolved, "actual_usd": actual, "reason": reason})

    def failure(self, asset, minute, stage, reason):
        self.collection_failures.put(f"{asset}:{utc(minute).isoformat()}:{stage}",
                                     {"asset": asset, "minute_at": minute, "stage": stage, "reason": reason})

    def failures(self, asset, start=None):
        rows = [dates(row) for row in self.collection_failures.values() if row["asset"] == asset]
        return sorted((row for row in rows if start is None or row["minute_at"] >= utc(start)),
                      key=lambda row: row["minute_at"], reverse=True)[:500]

    def heartbeat(self, worker_id, started_at, successful_assets):
        with self.workers.open() as stream:
            previous = self.workers.entries.get(worker_id)
            if previous and utc(previous["started_at"]) > utc(started_at):
                return
            self.workers.append(stream, worker_id, {
                "worker_id": worker_id, "started_at": started_at, "heartbeat_at": utc_now(),
                "successful_assets": successful_assets,
            })

    def health(self):
        workers = sorted((dates(row) for row in self.workers.values()),
                         key=lambda row: row["heartbeat_at"], reverse=True)[:8]
        activity = []
        for asset in _oracle_assets():
            rows = self.history(asset)
            if rows:
                activity.append({"asset": asset,
                                 "last_prediction": max(row["recorded_at"] for row in rows),
                                 "last_resolution": max((row["resolved_at"] for row in rows
                                                         if row["resolved_at"]), default=None)})
        return workers, activity
