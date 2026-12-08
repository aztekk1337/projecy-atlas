"""Walk-forward contract probability research. Labels come from finalized Kalshi markets."""

from dataclasses import dataclass
import hashlib
import json
import math

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from oracle_jsonl import utc

CHECKPOINTS = (15, 10, 5, 1)
MIN_CONTRACTS = 80
VERSION = "kalshi-cf-rti-v2"


def checkpoint(seconds):
    return next((level for level in CHECKPOINTS if 0 <= level * 60 - seconds < 15), None)


def features(terms, ticks, quote, now):
    seconds = (terms.closes - now).total_seconds()
    if not terms.opened <= now < terms.closes or not ticks or not quote:
        return None
    cutoff = int(now.timestamp() * 1000)
    recent = [tick for tick in ticks if cutoff - 60_000 < tick["source_ms"] <= cutoff]
    if len(recent) < 45 or cutoff - recent[-1]["source_ms"] > 3000:
        return None
    if any(b["source_ms"] - a["source_ms"] > 3000 for a, b in zip(recent, recent[1:])):
        return None
    if not 0 <= now.timestamp() - (quote.get("source") or 0) <= 30:
        return None
    volume = quote.get("volume")
    if volume is None or not math.isfinite(volume) or volume < 0:
        return None
    prices = np.array([tick["price"] for tick in recent])
    returns = np.diff(np.log(prices))
    current, strike = float(prices[-1]), float(terms.target)
    # Inside the settlement minute, require the exchange's official running window
    # and confirm it belongs to this contract. Never substitute a generic average.
    window_value = current
    if seconds < 60:
        window = recent[-1].get("window")
        if not isinstance(window, dict):
            return None
        try:
            start = int(window["window_start_ts_ms"])
            end = int(window["window_end_ts_exclusive"])
            count = int(window["window_size"])
            window_value = float(window["value"])
        except (KeyError, ValueError, TypeError, OverflowError):
            return None
        close_ms = int(terms.closes.timestamp() * 1000)
        if (abs(start - (close_ms - 60_000)) > 1000 or not start < end <= min(close_ms + 1000, cutoff + 1000)
                or not 0 < count <= 60 or not math.isfinite(window_value) or window_value <= 0):
            return None
    return [seconds, math.log(current / strike), float(returns.std()),
            float(np.log(prices[-1] / prices[0])), math.log1p(volume),
            math.log(window_value / strike)]


@dataclass
class Validated:
    model: object
    version: str
    scores: dict
    time_bands: set
    minimum: float
    maximum: float

    def probability(self, inputs):
        sec = inputs[0]
        level = checkpoint(sec)
        validated = level in self.scores if level is not None else int(sec // 30) in self.time_bands
        if not self.minimum <= sec <= self.maximum or not validated:
            return None
        return float(self.model.predict_proba([inputs])[0, 1])


def train(examples, outcomes, asset):
    groups = {}
    for row in examples:
        settled = outcomes.get(row["ticker"])
        if (row["asset"] != asset or not settled or row["close"] != settled["close"]
                or settled["source"] != "Kalshi finalized market REST"
                or utc(row["as_of"]) >= utc(row["close"])):
            continue
        groups.setdefault(row["ticker"], []).append(row)
    if len(groups) < MIN_CONTRACTS:
        return None
    ordered = sorted(groups, key=lambda ticker: utc(groups[ticker][0]["close"]))
    split = int(len(ordered) * .75)
    early, late = ordered[:split], ordered[split:]
    test_starts = min(utc(row["as_of"]) for ticker in late for row in groups[ticker])
    early = [ticker for ticker in early if utc(outcomes[ticker]["settled_at"]) <= test_starts]
    if len(early) < 40:
        return None
    items = [row for ticker in early for row in groups[ticker]]
    truth = [int(outcomes[row["ticker"]]["result"] == "yes") for row in items]
    if len(set(truth)) != 2:
        return None
    estimator = make_pipeline(StandardScaler(), LogisticRegression(C=.5, max_iter=500))
    estimator.fit([row["features"] for row in items], truth)
    baseline = float(np.mean([outcomes[key]["result"] == "yes" for key in early]))
    report = {}
    bands = set()
    windows = [(True, level) for level in CHECKPOINTS] + [(False, band) for band in range(31)]
    for is_checkpoint, level in windows:
        held = []
        for ticker in late:
            eligible = [row for row in groups[ticker] if (checkpoint(row["features"][0]) if is_checkpoint else int(row["features"][0] // 30)) == level]
            if eligible:
                held.append(max(eligible, key=lambda row: row["features"][0]))
        if len(held) < 16:
            continue
        ys = np.array([outcomes[row["ticker"]]["result"] == "yes" for row in held])
        if ys.sum() < 4 or (~ys).sum() < 4:
            continue
        p = estimator.predict_proba([row["features"] for row in held])[:, 1]
        error = float(np.mean((p - ys) ** 2))
        base_error = float(np.mean((baseline - ys) ** 2))
        if error >= base_error:
            continue
        if not is_checkpoint:
            bands.add(level)
        else:
            report[level] = {"holdout_contracts": len(held), "brier": error,
                             "baseline_brier": base_error, "accuracy": float(np.mean((p >= .5) == ys))}
    if not report:
        return None
    fingerprint = hashlib.sha256(json.dumps([items, [outcomes[t]["result"] for t in early]],
                                            sort_keys=True, default=str).encode()).hexdigest()[:12]
    seconds = [row["features"][0] for row in items]
    return Validated(estimator, f"{VERSION}-{asset}-{fingerprint}", report, bands, min(seconds), max(seconds))
