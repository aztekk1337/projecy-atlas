"""Causal experimental forecast-flip tracking. This module never sets Oracle's probability."""

from collections import deque
from dataclasses import dataclass, field
from math import isfinite

from oracle_prime import probability_motion
from oracle_quant_adapter import LIVE_VERSION

VERSION = "oracle-reversal-v1"
HORIZONS = (5, 10, 15, 30, 60, 180)


@dataclass(frozen=True)
class Thresholds:
    dominance: float = .55
    confirm: float = .55
    persistence: int = 4
    maximum_gap: float = 3.

    def __post_init__(self):
        if not .5 < self.dominance <= self.confirm < 1 or self.persistence < 1 or self.maximum_gap <= 0:
            raise ValueError("Invalid reversal thresholds")


@dataclass
class Radar:
    config: Thresholds = field(default_factory=Thresholds)
    ticker: str | None = None
    dominant: str | None = None
    pending: float | None = None
    pending_count: int = 0
    warning: bool = False
    samples: deque = field(default_factory=lambda: deque(maxlen=180))
    last: dict | None = None
    drift: float = 0.

    def reset(self, ticker):
        self.ticker = ticker
        self.dominant = self.pending = None
        self.pending_count = 0
        self.warning = False
        self.samples.clear()
        self.last = None
        self.drift = 0.

    def update(self, ticker, estimate, now):
        p = estimate.get("probability_yes")
        ms = estimate.get("source_ms")
        config = self.config
        if ticker != self.ticker:
            self.reset(ticker)
        if (p is None or ms is None or not isfinite(p) or not 0 <= p <= 1
                or not 0 <= now - ms / 1000 <= min(3., config.maximum_gap)):
            self.reset(ticker)
            return {"state": "Insufficient evidence"}
        stamp = ms / 1000
        if self.samples and stamp <= self.samples[-1][0]:
            return {**self.last, "event": None}
        if self.samples and stamp - self.samples[-1][0] > config.maximum_gap:
            self.reset(ticker)
        prior = self.samples[-1][1] if self.samples else None
        self.samples.append((stamp, p))
        motion = probability_motion(list(self.samples)[-3:])
        velocity, acceleration = motion or (None, None)
        raw = "YES" if p >= config.dominance else "NO" if p <= round(1 - config.dominance, 12) else None
        event, detection_seconds = None, None
        if self.dominant is None and raw:
            self.dominant = raw
        state = "Neutral or conflicting signals"
        origin = self.dominant
        if self.dominant:
            side = self.dominant
            sign = 1 if side == "YES" else -1
            opposite = "NO" if side == "YES" else "YES"
            centered = sign * (p - .5)
            worsening = velocity is not None and sign * velocity < -.002
            self.drift = min(0., self.drift + (sign * (p - prior) if prior is not None else 0.) + .002)
            confirmed_band = p >= config.confirm if side == "NO" else p <= round(1 - config.confirm, 12)
            if confirmed_band:
                self.pending = stamp if self.pending is None else self.pending
                self.pending_count += 1
                if self.pending_count >= config.persistence and stamp - self.pending >= config.persistence - 1:
                    detection_seconds = stamp - self.pending
                    self.dominant = opposite
                    self.warning = False
                    self.pending = None
                    self.pending_count = 0
                    self.drift = 0.
                    event = "confirmed"
                    state = f"Confirmed forecast flip to {opposite}"
            else:
                self.pending = None
                self.pending_count = 0
            if event is None:
                if centered <= 0 or (centered <= .10 and worsening and self.drift <= -.01):
                    state = f"Potential {side}-to-{opposite} reversal"
                    if not self.warning:
                        event = "warning"
                    self.warning = True
                else:
                    if self.warning:
                        event = "cancelled"
                    self.warning = False
                    state = f"{side} weakening" if worsening or raw is None else f"{side} dominant"

        factors = (estimate.get("factors") or {}).get("measured", {})
        prime = estimate.get("prime") or {}
        names = ("Price acceleration", "5-second return", "Order-flow imbalance",
                 "Cumulative volume delta", "Microprice deviation", "Volatility regime",
                 "Aggressive buy volume", "Aggressive sell volume")
        measured = {name: factors[name]["value"] for name in names if name in factors}
        previous_fields = self.last.get("measured", {}) if self.last else {}
        changes = [name for name in ("Order-flow imbalance", "Microprice deviation")
                   if measured.get(name, 0) * previous_fields.get(name, 0) < 0]
        price_return = measured.get("5-second return", 0.)
        volume_delta = measured.get("Cumulative volume delta", 0.)
        cvd_divergence = price_return * volume_delta < 0
        pressure = ("5-second return", "Price acceleration", "Order-flow imbalance",
                    "Cumulative volume delta", "Microprice deviation")
        opposite_sign = -1 if origin == "YES" else 1 if origin == "NO" else 0
        confirming = [name for name in pressure if measured.get(name, 0) * opposite_sign > 0]
        conflicting = [name for name in pressure if measured.get(name, 0) * opposite_sign < 0]
        micro = estimate.get("microflow") or {}
        signals = micro.get("features") or {}
        if micro.get("source") is not None and 0 <= now - micro["source"] <= 3:
            if "body_acceleration" in signals:
                measured["Micro candle acceleration"] = signals["body_acceleration"]
            if "streak" in signals:
                measured["Micro candle streak"] = signals["streak"]
        self.last = {"state": state, "event": event, "dominant": self.dominant,
                     "origin": origin, "previous_probability": prior, "probability_yes": p, "stamp": stamp,
                     "velocity": velocity, "acceleration": acceleration, "cusum": self.drift,
                     "measured": measured, "sign_changes": changes, "cvd_divergence": cvd_divergence,
                     "confirming": confirming, "conflicting": conflicting, "structure": prime.get("structure", {}).get("5", {}).get("event"),
                     "model_version": LIVE_VERSION,
                     "detection_seconds": detection_seconds}
        return self.last


class ReversalRecorder:
    """Single collector writer for private experimental samples and immutable revision events."""

    def __init__(self, root):
        from pathlib import Path
        from oracle_jsonl import Journal

        self.root = Path(root)
        self.events = Journal(self.root / "reversal-events.jsonl", timestamp_field="as_of")
        self.samples = None
        self.day = None
        self.radar = {}

    def record(self, terms, ticks, quote, now):
        from oracle_factors import factor_snapshot
        from oracle_jsonl import Journal
        from oracle_leviathan import checkpoint_snapshot
        from oracle_prime import attach_prime
        from oracle_quant_adapter import live_forecast

        radar = self.radar.setdefault(terms.asset, Radar())
        estimate = live_forecast(terms, ticks, now, simulate=False)
        estimate["factors"] = factor_snapshot(terms, ticks, quote, estimate, now)
        attach_prime(terms, ticks, quote, estimate, now)
        if quote.get("microflow"):
            estimate["microflow"] = quote["microflow"]
        previous = radar.samples[-1][0] if radar.ticker == terms.ticker and radar.samples else None
        reading = radar.update(terms.ticker, estimate, now.timestamp())
        stamp = reading.get("stamp")
        if stamp is None or previous is not None and stamp <= previous:
            return
        day = now.date().isoformat()
        if day != self.day:
            self.samples = Journal(self.root / f"reversal-samples-{day}.jsonl")
            self.day = day
        key = f"{terms.ticker}:{int(stamp * 1000)}:{VERSION}"
        row = {**terms.as_record(), **reading, "as_of": now, "id": key, "radar_version": VERSION}
        flow = checkpoint_snapshot(quote, now.timestamp(), terms.ticker)
        if flow:
            row["leviathan"] = flow
        if quote.get("microflow"):
            row["microflow"] = quote["microflow"]
        self.samples.put(key, row)
        if reading["event"]:
            self.events.put(key, row)
