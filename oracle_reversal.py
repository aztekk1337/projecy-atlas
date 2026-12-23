"""Causal experimental forecast-flip tracking. This module never sets Oracle's probability."""

from collections import deque
from dataclasses import dataclass, field
from math import isfinite, log

from oracle_bocpd import BOCPD, combine as combine_bocpd
from oracle_prereversal import EARLY_CENTERED, attach_spot, pre_reversal_features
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
    returns: BOCPD = field(default_factory=BOCPD)
    flow: BOCPD = field(default_factory=lambda: BOCPD(hazard=1. / 40.))
    odds: BOCPD = field(default_factory=lambda: BOCPD(hazard=1. / 45., beta0=1e-3))
    last_price: float | None = None
    last_probability: float | None = None

    def reset(self, ticker):
        self.ticker = ticker
        self.dominant = self.pending = None
        self.pending_count = 0
        self.warning = False
        self.samples.clear()
        self.last = None
        self.drift = 0.
        self.returns.reset()
        self.flow.reset()
        self.odds.reset()
        self.last_price = self.last_probability = None

    def _bocpd(self, estimate):
        price = estimate.get("reference_price")
        if price is not None and isfinite(price) and price > 0:
            if self.last_price:
                self.returns.update(log(price / self.last_price))
            self.last_price = float(price)
        p = estimate.get("probability_yes")
        if p is not None and isfinite(p):
            if self.last_probability is not None:
                self.odds.update(p - self.last_probability)
            self.last_probability = float(p)
        leviathan = estimate.get("leviathan") or {}
        delta = ((leviathan.get("windows") or {}).get("5") or {}).get("delta")
        if delta is not None and isfinite(delta):
            self.flow.update(float(delta))
        snapshot = combine_bocpd(self.returns.snapshot(), self.flow.snapshot(), self.odds.snapshot())
        estimate["bocpd"] = snapshot
        return snapshot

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
        bocpd = self._bocpd(estimate)
        raw = "YES" if p >= config.dominance else "NO" if p <= round(1 - config.dominance, 12) else None
        event, detection_seconds = None, None
        if self.dominant is None and raw:
            self.dominant = raw
        state = "Neutral or conflicting signals"
        origin = self.dominant
        pre = pre_reversal_features(estimate, origin, now)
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
                early = (centered <= EARLY_CENTERED and pre["early_warning"]
                         and (pre["components"] >= 1 or (bocpd.get("score") or 0) >= .55))
                if centered <= 0 or (centered <= .10 and worsening and self.drift <= -.01) or early:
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
                 "Aggressive buy volume", "Aggressive sell volume", "Jump detection",
                 "Lead-lag", "Coinbase momentum", "Kraken momentum")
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
                     "detection_seconds": detection_seconds,
                     "pre_reversal": pre, "bocpd": bocpd,
                     "early_warning": bool(pre.get("early_warning") and event == "warning")}
        return self.last


def enrich_estimate(estimate, quote, ticks, now, streams=None, asset=None):
    """Attach causal flow, spot and factor context without changing probability_yes."""
    quote = dict(quote or {})
    if asset:
        attach_spot(quote, asset, now.timestamp() if hasattr(now, "timestamp") else now, streams)
    if quote.get("leviathan"):
        estimate["leviathan"] = quote["leviathan"]
    if quote.get("microflow"):
        estimate["microflow"] = quote["microflow"]
    if quote.get("spot"):
        estimate["spot"] = quote["spot"]
    return estimate, quote


class ReversalRecorder:
    """Single collector writer for private experimental samples and immutable revision events."""

    def __init__(self, root, streams=None):
        from pathlib import Path
        from oracle_jsonl import Journal

        self.root = Path(root)
        self.events = Journal(self.root / "reversal-events.jsonl", timestamp_field="as_of")
        self.samples = None
        self.day = None
        self.radar = {}
        self.streams = streams or {}

    def record(self, terms, ticks, quote, now):
        from oracle_factors import factor_snapshot
        from oracle_jsonl import Journal
        from oracle_leviathan import checkpoint_snapshot
        from oracle_prime import attach_prime
        from oracle_quant_adapter import live_forecast

        radar = self.radar.setdefault(terms.asset, Radar())
        estimate = live_forecast(terms, ticks, now, simulate=False)
        estimate, quote = enrich_estimate(estimate, quote, ticks, now, self.streams, terms.asset)
        estimate["factors"] = factor_snapshot(terms, ticks, quote, estimate, now)
        attach_prime(terms, ticks, quote, estimate, now)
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
        if estimate.get("spot"):
            row["spot"] = {name: {key: view.get(key) for key in
                                  ("version", "source", "price_change_5s", "price_change_15s",
                                   "absorption", "exhaustion", "divergence", "last_price")}
                           for name, view in estimate["spot"].items()}
        self.samples.put(key, row)
        if reading["event"]:
            self.events.put(key, row)
