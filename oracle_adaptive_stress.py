"""Reproducible, offline synthetic settlement benchmark. Contains no market observations."""

import argparse
import json
from pathlib import Path

import numpy as np
from scipy.special import ndtr

from oracle_prime_validation import fit_weights

CHECKPOINTS = (900, 600, 300, 180, 60, 30, 10)
SCENARIOS = ("random", "bull", "bear", "sideways", "sudden_reversal", "gradual_reversal",
             "false_breakout", "exhaustion", "volatility_spike", "liquidity_depletion", "jump",
             "conflicting_signals", "final_minute_change", "missing_or_stale")
MODELS = ("gaussian", "student_t_mc", "gaussian_mc", "index_vs_target", "momentum", "base_rate", "adaptive_shadow")
TRAIN_FRACTION = .3
OPEN, CLOSE = 90, 990
STRIKE = 50_000.
THRESHOLD = STRIKE - .005


def generate(kind, rng, size):
    """Price paths end at the official final-minute boundary, inclusive."""
    t = np.arange(1, CLOSE + 1) - OPEN
    innovations = rng.normal(0, .6, (size, CLOSE))
    direction = rng.choice((-1, 1), (size, 1))
    if kind == "bull":
        innovations += .07
    elif kind == "bear":
        innovations -= .07
    elif kind == "sideways":
        innovations[:, ::2] = -innovations[:, 1::2] + .1 * innovations[:, ::2]
    elif kind == "sudden_reversal":
        innovations += direction * np.where(t < 500, .10, -.19)
    elif kind == "gradual_reversal":
        innovations += direction * np.clip((450 - t) / 3500, -.13, .13)
    elif kind == "false_breakout":
        innovations += direction * np.where((350 <= t) & (t < 410), .40, np.where((410 <= t) & (t < 470), -.40, 0))
    elif kind == "exhaustion":
        innovations += direction * np.maximum(0, .18 - t / 3000)
    elif kind == "volatility_spike":
        innovations[:, OPEN + 550:] *= 3
    elif kind == "liquidity_depletion":
        # Price impact proxy only. No synthetic order book is scored as a real feed.
        innovations[:, OPEN + 500:] *= rng.choice((.35, 4.), (size, CLOSE - OPEN - 500), p=(.9, .1))
    elif kind == "jump":
        innovations[np.arange(size), rng.integers(OPEN, CLOSE, size)] += direction[:, 0] * 22
    elif kind == "conflicting_signals":
        # Long and short return signs can disagree after the imposed opposing shocks.
        innovations += direction * (np.where(t < 620, .10, 0) + np.where((620 <= t) & (t < 690), -.48, 0))
    elif kind == "final_minute_change":
        innovations[:, CLOSE - 30:] += direction * .7
    paths = np.column_stack((np.full(size, STRIKE), STRIKE + np.cumsum(innovations, axis=1)))
    paths += (STRIKE - paths[:, 31:91].mean(axis=1))[:, None]
    return paths


def draw_errors(waiting):
    rng = np.random.default_rng(42)
    weights = np.sqrt(np.diff(waiting, prepend=0)) * np.arange(len(waiting), 0, -1) / 60
    student = (rng.standard_t(5, (2048, len(weights))) * np.sqrt(3 / 5)) @ weights
    normal = rng.standard_normal((2048, len(weights))) @ weights
    return np.sort(student), np.sort(normal), np.linalg.norm(weights)


def state(paths, remaining):
    at = CLOSE - remaining
    # Exactly the 91 points in the 90-second adapter window at integer source timestamps.
    squared = np.diff(paths[:, at - 90:at + 1], axis=1) ** 2
    decay = 2 ** (-1 / 30)
    variance = squared[:, 0] * decay ** 89 + (1 - decay) * squared[:, 1:] @ (decay ** np.arange(88, -1, -1))
    current = paths[:, at]
    observed = max(0, 60 - remaining)
    previous = paths[:, CLOSE - 59:at + 1].sum(axis=1) if observed else 0.
    mean = (previous + (60 - observed) * current) / 60
    sigma = np.sqrt(variance)
    return (THRESHOLD - mean) / sigma, current, sigma, at


def forecast(paths, remaining, draws):
    gap, current, sigma, at = state(paths, remaining)
    student, normal, sd = draws
    p = ndtr(-gap / sd)
    st = (len(student) - np.searchsorted(student, gap)) / len(student)
    ga = (len(normal) - np.searchsorted(normal, gap)) / len(normal)
    index = (current >= THRESHOLD).astype(float)
    momentum = (current > paths[:, at - 30]).astype(float)
    persistent = np.abs(current - paths[:, at - 30]) / (sigma * np.sqrt(30)) >= 1.
    return np.column_stack((p, st, ga, index, momentum)), persistent


def score(y, probabilities):
    if len(y) == 0:
        return {"n": 0}
    p = np.clip(probabilities, 1e-12, 1 - 1e-12)
    bins = np.minimum(9, (p * 10).astype(int))
    return {"n": int(len(y)), "accuracy": float(np.mean((p >= .5) == y)),
            "brier": float(np.mean((p - y) ** 2)),
            "log_loss": float(np.mean(-np.where(y, np.log(p), np.log1p(-p)))),
            "calibration": [{"bin": int(i), "n": int((bins == i).sum()), "mean": float(p[bins == i].mean()),
                             "observed": float(y[bins == i].mean())} for i in np.unique(bins)]}


def first_streak(crossing, length):
    from numpy.lib.stride_tricks import sliding_window_view

    streaks = sliding_window_view(crossing, length, axis=1).all(axis=-1)
    return np.where(streaks.any(axis=1), streaks.argmax(axis=1), -1)


def reversal_stress(seed):
    """Use a separate synthetic population and a ten-observation sustained target."""
    rng = np.random.default_rng(seed + 1)
    horizon = np.arange(210, 20, -1)
    paths = np.concatenate([generate(kind, rng, 120) for kind in SCENARIOS])
    frames = []
    for remaining in horizon:
        waiting = np.arange(max(1, remaining - 59), remaining + 1)
        weights = np.sqrt(np.diff(waiting, prepend=0)) * np.arange(len(waiting), 0, -1) / 60
        frames.append(ndtr(-state(paths, remaining)[0] / np.linalg.norm(weights)))
    odds = np.column_stack(frames)
    direction = np.where(odds[:, 0] >= .55, 1, np.where(odds[:, 0] <= .45, -1, 0))
    crossing = direction[:, None] * (odds - .5) <= -.05
    crossing = crossing[direction != 0]
    truth = first_streak(crossing, 10)
    # State labels are independent of which confirmation setting is selected.
    split = np.arange(len(truth)) % 3 == 0

    def metrics(target, alerts):
        y, seen = target >= 0, alerts >= 0
        true = y & seen
        return {"n": int(len(y)), "events": int(y.sum()), "alerts": int(seen.sum()),
                "precision": float(true.sum() / seen.sum()) if seen.any() else None,
                "recall": float(true.sum() / y.sum()) if y.any() else None,
                "false_positive_rate": float(seen[~y].mean()) if (~y).any() else None,
                "mean_delay_from_sustained_onset_seconds": float((alerts[true] - target[true]).mean()) if true.any() else None}

    detectors = {n: np.where((first := first_streak(crossing, n)) >= 0, first + n - 1, -1)
                 for n in (1, 2, 4, 6)}
    development = {n: metrics(truth[split], alerts[split]) for n, alerts in detectors.items()}
    def f1(row):
        p, r = row["precision"] or 0., row["recall"] or 0.
        return 2 * p * r / (p + r) if p + r else 0.
    selected = max(development, key=lambda n: (f1(development[n]), -n))
    return {"simulated_paths": len(paths), "selected_on_development": selected, "target_streak": 10,
            "holdout": {str(n): metrics(truth[~split], alerts[~split]) for n, alerts in detectors.items()}}


def benchmark(per_scenario=7200, seed=2217):
    if not 40 <= per_scenario <= 20000:
        raise ValueError("per-scenario count must be between 40 and 20,000")
    rng = np.random.default_rng(seed)
    draws = {h: draw_errors(np.arange(max(1, h - 59), h + 1)) for h in CHECKPOINTS}
    records = {h: [] for h in CHECKPOINTS}
    for scenario, kind in enumerate(SCENARIOS):
        for start in range(0, per_scenario, 512):
            size = min(512, per_scenario - start)
            paths = generate(kind, rng, size)
            result = paths[:, -60:].mean(axis=1) >= THRESHOLD
            is_fit = np.arange(start, start + size) < int(per_scenario * TRAIN_FRACTION)
            for h in CHECKPOINTS:
                p, regime = forecast(paths, h, draws[h])
                valid = np.ones(size, dtype=bool) if kind != "missing_or_stale" else rng.random(size) > .5
                records[h].append(np.column_stack((p, result, is_fit, regime, valid, np.full(size, scenario))))
    report = {}
    for h, parts in records.items():
        rows = np.concatenate(parts)
        fit = rows[(rows[:, 6] == 1) & (rows[:, 8] == 1)]
        all_test = rows[rows[:, 6] == 0]
        test = all_test[all_test[:, 8] == 1]
        base = float(fit[:, 5].mean())
        shadow = test[:, 0].copy()
        weights = {}
        for regime in (0, 1):
            train = fit[fit[:, 7] == regime]
            selected = test[:, 7] == regime
            weight = fit_weights(train[:, :3], train[:, 5]) if len(train) >= 20 else np.array([1., 0., 0.])
            shadow[selected] = test[selected, :3] @ weight
            weights[str(regime)] = weight.tolist()
        y = test[:, 5].astype(bool)
        probabilities = np.column_stack((test[:, :5], np.full(len(test), base), shadow))
        report[str(h)] = {"coverage": len(test) / len(all_test), "eligible": len(test), "attempted": len(all_test),
                          "weights_by_regime": weights,
                          "models": {name: score(y, probabilities[:, i]) for i, name in enumerate(MODELS)},
                          "by_scenario": {kind: {name: score(y[test[:, 9] == k], probabilities[test[:, 9] == k, i])
                                                  for i, name in enumerate(MODELS)}
                                          for k, kind in enumerate(SCENARIOS)}}
    return {"kind": "synthetic", "seed": seed, "simulated_contracts": per_scenario * len(SCENARIOS),
            "score_holdout_per_scenario": per_scenario - int(per_scenario * TRAIN_FRACTION),
            "real_contracts": 0, "checkpoints": report, "reversal_stress": reversal_stress(seed)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--per-scenario", type=int, default=7200)
    parser.add_argument("--seed", type=int, default=2217)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    from threadpoolctl import threadpool_limits

    with threadpool_limits(limits=1):
        result = benchmark(args.per_scenario, args.seed)
    args.output.write_text(json.dumps(result, allow_nan=False, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main()
