"""Frozen chronological consensus study for the independent settlement models."""

import numpy as np
from sklearn.linear_model import LogisticRegression

from oracle_jsonl import utc
from oracle_prime import VERSION
from oracle_quant_validation import compare

MEMBERS = ("Gaussian", "Student-t Monte Carlo", "Gaussian Monte Carlo")


def fit_weights(x, y):
    """Nonnegative unit-sum weights on a fixed simplex grid using joint Brier loss."""
    residual = x - y[:, None]
    covariance = residual.T @ residual / len(y)
    # Favor the existing Gaussian if competing weights have indistinguishable risk.
    grid = np.array([(a, b, 20 - a - b) for a in range(20, -1, -1) for b in range(21 - a)]) / 20
    loss = np.einsum("ij,jk,ik->i", grid, covariance, grid) + .001 * (1 - grid[:, 0])
    return grid[int(loss.argmin())]


def evaluate(rows, outcomes, holdout_start, min_fit=80, min_calibration=40, min_holdout=100):
    eligible = []
    seen = set()
    for row in sorted(rows, key=lambda item: utc(item["as_of"])):
        snapshot = row.get("prime") or {}
        ticker = row["ticker"]
        outcome = outcomes.get(ticker)
        if ticker in seen or snapshot.get("version") != VERSION or not outcome:
            continue
        issued, close, resolved = map(utc, (row["as_of"], row["close"], outcome["settled_at"]))
        if (outcome.get("source") != "Kalshi finalized market REST" or outcome.get("result") not in ("yes", "no")
                or utc(outcome["close"]) != close or not issued < close <= resolved):
            continue
        inputs = [snapshot["independent_models"].get(name) for name in MEMBERS]
        if any(value is None or not 0 <= value <= 1 for value in inputs):
            continue
        seen.add(ticker)
        eligible.append((row, issued, close, resolved, inputs, int(outcome["result"] == "yes")))
    before = [item for item in eligible if item[3] < holdout_start]
    middle = before[max(min_fit, len(before) * 2 // 3):]
    fit = [item for item in before if middle and item[3] < middle[0][1]]
    test = [item for item in eligible if item[1] >= holdout_start]
    counts = {"fit": len(fit), "calibration": len(middle), "holdout": len(test)}
    if (len(fit) < min_fit or len(middle) < min_calibration or len(test) < min_holdout
            or len({item[5] for item in middle}) < 2):
        return {"status": "insufficient_sample", **counts}
    weights = fit_weights(np.asarray([item[4] for item in fit]), np.asarray([item[5] for item in fit]))
    calibration_x = np.asarray([item[4] for item in middle]) @ weights
    calibrator = LogisticRegression(C=1.).fit(calibration_x.reshape(-1, 1), [item[5] for item in middle])
    raw = np.asarray([item[4] for item in test]) @ weights
    calibrated = calibrator.predict_proba(raw.reshape(-1, 1))[:, 1]
    results, benchmarks = {}, {}
    training_base = sum(item[5] for item in fit) / len(fit)
    scalars = {
        "historical_base_rate": [training_base] * len(test),
        "market_midpoint": [item[0].get("market_midpoint") for item in test],
        "prior_oracle": [item[0].get("champion_probability") for item in test],
        "index_vs_target": [float(float(row["reference_price"]) >= float(row["target"]))
                            if "reference_price" in row and "target" in row else None for row, *_ in test],
    }
    for label, predictions in (("weighted", raw), ("calibrated", calibrated)):
        pairs = [{"ticker": row["ticker"], "as_of": issued.timestamp(), "close": close.timestamp(),
                  "settled_at": resolved.timestamp(), "outcome": y, "candidate": float(p), "baseline": x[0]}
                 for (row, issued, close, resolved, x, y), p in zip(test, predictions)]
        results[label] = compare(pairs, min_contracts=min_holdout)
        benchmarks[label] = {
            name: compare(({**pair, "baseline": value} for pair, value in zip(pairs, values)
                           if value is not None), min_contracts=min_holdout)
            for name, values in scalars.items()
        }
    return {"status": "research_only", **counts, "weights": dict(zip(MEMBERS, map(float, weights))),
            "versus_gaussian": results, "other_benchmarks": benchmarks}
