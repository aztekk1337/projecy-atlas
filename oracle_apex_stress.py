"""Evaluate Apex residual research on paired synthetic paths. No real data or fit artifacts."""

import argparse
import json

import numpy as np
from threadpoolctl import threadpool_limits

from oracle_adaptive_stress import CHECKPOINTS, CLOSE, SCENARIOS, THRESHOLD, draw_errors, forecast, generate, score
from oracle_apex_validation import fit_residual


def benchmark(per_scenario=300, seed=3142):
    if not 100 <= per_scenario <= 2000:
        raise ValueError("Choose between 100 and 2,000 paths per eligible scenario")
    checkpoints = {h: [] for h in CHECKPOINTS}
    rng = np.random.default_rng(seed)
    draws = {h: draw_errors(np.arange(max(1, h - 59), h + 1)) for h in CHECKPOINTS}
    # The preexisting benchmark evaluates missing/stale feed abstentions. This
    # paired residual test scores only eligible forecast-time observations.
    scenarios = [kind for kind in SCENARIOS if kind != "missing_or_stale"]
    for kind in scenarios:
        paths = generate(kind, rng, per_scenario)
        y = paths[:, -60:].mean(axis=1) >= THRESHOLD
        for h in CHECKPOINTS:
            at = CLOSE - h
            p, _ = forecast(paths, h, draws[h])
            x = np.column_stack((paths[:, at] - paths[:, at - 5],
                                 paths[:, at] - paths[:, at - 30],
                                 np.std(np.diff(paths[:, at - 30:at + 1]), axis=1)))
            checkpoints[h].append((x, p[:, 0], y))
    report = {}
    cut = per_scenario // 2
    for h, batches in checkpoints.items():
        train = [np.concatenate([batch[i][:cut] for batch in batches]) for i in range(3)]
        test = [np.concatenate([batch[i][cut:] for batch in batches]) for i in range(3)]
        fit = fit_residual(train[0], train[2], train[1])
        residual = fit(test[0], test[1])
        report[h] = {"gaussian": score(test[2], test[1]), "apex_residual": score(test[2], residual)}
    return {"kind": "synthetic_only", "seed": seed, "paths": per_scenario * len(scenarios), "checkpoints": report}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--per-scenario", type=int, default=300)
    parser.add_argument("--seed", type=int, default=3142)
    args = parser.parse_args()
    with threadpool_limits(limits=1):
        print(json.dumps(benchmark(args.per_scenario, args.seed), allow_nan=False))


if __name__ == "__main__":
    main()
