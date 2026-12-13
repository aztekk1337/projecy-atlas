"""Chronological residual challenger and evidence ablation on finalized Kalshi contracts."""

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit, logit, softmax
from sklearn.linear_model import LogisticRegression

from oracle_leviathan import research_features
from oracle_multi_signal import factor_vector
from oracle_microflow import research_vector as micro_features
from oracle_jsonl import utc
from oracle_model_scorecard import matched_scorecard
from oracle_prime_validation import MEMBERS, fit_weights
from oracle_quant_validation import compare

VERSION = "apex-residual-v1"


def fit_residual(x, y, base, penalty=2.):
    """A penalized logistic correction with a fixed baseline logit offset."""
    x, y, base = np.asarray(x), np.asarray(y), np.asarray(base)
    center, scale = x.mean(axis=0), x.std(axis=0)
    scale[scale == 0] = 1.
    design = np.column_stack((np.ones(len(y)), ((x - center) / scale).clip(-8, 8)))
    offset = logit(base.clip(1e-5, 1 - 1e-5))

    def objective(w):
        z = offset + design @ w
        return (float(np.sum(np.logaddexp(0, z) - y * z) + .5 * penalty * (w @ w)),
                design.T @ (expit(z) - y) + penalty * w)

    solution = minimize(objective, np.zeros(design.shape[1]), jac=True, method="L-BFGS-B", options={"maxiter": 200})
    if not solution.success or not np.isfinite(solution.x).all():
        raise ValueError("Apex residual fit did not converge")

    def predict(inputs, p):
        p = np.asarray(p).clip(1e-5, 1 - 1e-5)
        matrix = np.column_stack((np.ones(len(p)), ((np.asarray(inputs) - center) / scale).clip(-8, 8)))
        return expit(logit(p) + matrix @ solution.x)

    return predict


def evaluate(rows, outcomes, cutoff, min_fit=120, min_calibration=50, min_holdout=100):
    eligible = []
    seen = set()
    for row in sorted(rows, key=lambda item: utc(item["as_of"])):
        ticker = row["ticker"]
        outcome = outcomes.get(ticker)
        if ticker in seen or not outcome or outcome.get("source") != "Kalshi finalized market REST":
            continue
        at, close, resolved = map(utc, (row["as_of"], row["close"], outcome["settled_at"]))
        p = row.get("probability_yes")
        if (p is None or not 0 <= p <= 1 or not at < close <= resolved
                or utc(outcome["close"]) != close or outcome["result"] not in ("yes", "no")):
            continue
        factors = row.get("factors", {}).get("measured", {})
        regime = factors.get("Volatility regime", {}).get("value")
        condition = 1 if regime is not None and regime >= 1 else 0 if regime is not None else -1
        distance = (row.get("adaptive_path") or {}).get("distance_in_30s_sigma")
        # Missing observations carry an explicit presence flag rather than an invented signal.
        reference = factor_vector(row) + [distance if distance is not None else 0., float(distance is not None)]
        flow = research_features(row, at.timestamp())
        market = row.get("market_midpoint")
        if market is not None and not 0 <= market <= 1:
            market = None
        estimates = (row.get("prime") or {}).get("independent_models") or {}
        prime = [estimates.get(name) for name in MEMBERS]
        seen.add(ticker)
        eligible.append((row, at, close, resolved, float(p), int(outcome["result"] == "yes"),
                         reference, flow, market, prime, condition, micro_features(row, at.timestamp())))
    before = [item for item in eligible if item[3] < cutoff]
    split = max(min_fit, len(before) * 2 // 3)
    calibration = before[split:]
    fit = [item for item in before[:split] if calibration and item[3] < calibration[0][1]]
    test = [item for item in eligible if item[1] >= cutoff]
    counts = {"fit": len(fit), "calibration": len(calibration), "holdout": len(test)}
    if (len(fit) < min_fit or len(calibration) < min_calibration or len(test) < min_holdout
            or any(len({item[5] for item in group}) < 2 for group in (fit, calibration, test))):
        return {"version": VERSION, "status": "insufficient_sample", **counts}

    def pairs(items, estimates, baseline):
        return [{"ticker": item[0]["ticker"], "as_of": item[1].timestamp(), "close": item[2].timestamp(),
                 "settled_at": item[3].timestamp(), "outcome": item[5],
                 "candidate": float(p), "baseline": float(b)}
                for item, p, b in zip(items, estimates, baseline)]

    def inputs(items, features):
        return [features(item) for item in items], [item[4] for item in items]

    def study(fit, calibration, test, feature):
        train_x, train_p = inputs(fit, feature)
        model = fit_residual(train_x, [item[5] for item in fit], train_p)
        calibrate = model(*inputs(calibration, feature)).clip(1e-5, 1 - 1e-5)
        mapper = LogisticRegression(C=1.).fit(logit(calibrate).reshape(-1, 1), [item[5] for item in calibration])
        raw = model(*inputs(test, feature))
        calibrated = mapper.predict_proba(logit(raw.clip(1e-5, 1 - 1e-5)).reshape(-1, 1))[:, 1]
        return raw, calibrated, calibrate

    def metrics(items, predictions):
        result = {"versus_gaussian": compare(pairs(items, predictions, [item[4] for item in items]),
                                            min_contracts=min_holdout),
                  "by_regime": {}}
        for name, value in (("expanding", 1), ("quieter", 0), ("unobserved", -1)):
            subset = [(item, p) for item, p in zip(items, predictions) if item[10] == value]
            result["by_regime"][name] = compare(
                pairs([item for item, _ in subset], [p for _, p in subset], [item[4] for item, _ in subset]),
                min_contracts=min_holdout)
        result["calibration"] = []
        for i in range(10):
            group = [(item[5], p) for item, p in zip(items, predictions) if min(9, int(10 * p)) == i]
            if group:
                y, p = zip(*group)
                result["calibration"].append({"bin": i, "n": len(group), "predicted": float(np.mean(p)),
                                              "observed": float(np.mean(y))})
        return result

    results = {}
    raw, calibrated, learned_on_fit = study(fit, calibration, test, lambda item: item[6])
    results["reference_residual"] = metrics(test, raw)
    results["reference_calibrated"] = metrics(test, calibrated)
    # Equal prior mass over two fixed alternatives, updated with held calibration
    # likelihood. This is a descriptive Bayesian mixture, not a promotion gate.
    cal_p = np.column_stack(([item[4] for item in calibration], learned_on_fit)).clip(1e-5, 1 - 1e-5)
    cal_y = np.array([bool(item[5]) for item in calibration])
    weights = softmax(np.log(np.where(cal_y[:, None], cal_p, 1 - cal_p)).sum(axis=0))
    mixture = np.column_stack(([item[4] for item in test], raw)) @ weights
    results["reference_bayesian_mixture"] = metrics(test, mixture)
    results["reference_bayesian_mixture"]["weights"] = dict(zip(("gaussian", "residual"), map(float, weights)))
    # Regime-dependent expert. Fall back to the pooled model when sparse.
    adaptive = calibrated.copy()
    for condition in (0, 1):
        index = [i for i, row in enumerate(test) if row[10] == condition]
        f = [item for item in fit if item[10] == condition]
        c = [item for item in calibration if item[10] == condition]
        if (index and len(f) >= min_fit and len(c) >= min_calibration
                and len({item[5] for item in f}) == 2 and len({item[5] for item in c}) == 2):
            _, expert, _ = study(f, c, [test[i] for i in index], lambda item: item[6])
            adaptive[index] = expert
    results["reference_regime_experts"] = metrics(test, adaptive)

    matched = [[item for item in group if item[7] is not None and item[8] is not None]
               for group in (fit, calibration, test)]
    f, c, t = matched
    if (len(f) >= min_fit and len(c) >= min_calibration and len(t) >= min_holdout
            and len({item[5] for item in f}) == 2 and len({item[5] for item in c}) == 2):
        for name, feature in {
            "market_cohort_reference_ablation": lambda item: item[6],
            "market_cohort_flow_ablation": lambda item: item[6] + item[7],
            "market_informed_residual": lambda item: item[6] + item[7] + [item[8]],
        }.items():
            _, prediction, _ = study(f, c, t, feature)
            results[name] = metrics(t, prediction)
            results[name]["versus_midpoint"] = compare(pairs(t, prediction, [item[8] for item in t]),
                                                       min_contracts=min_holdout)

    micro_cohort = [[item for item in group if item[11] is not None] for group in (fit, calibration, test)]
    mf, mc, mt = micro_cohort
    if (len(mf) >= min_fit and len(mc) >= min_calibration and len(mt) >= min_holdout
            and len({item[5] for item in mf}) == 2 and len({item[5] for item in mc}) == 2):
        for name, columns in {
            "micro_cohort_reference_ablation": lambda item: item[6],
            "micro_cohort_market_informed": lambda item: item[6] + item[11],
        }.items():
            _, predictions, _ = study(mf, mc, mt, columns)
            results[name] = metrics(mt, predictions)

    prime_fit = [item for item in fit if all(p is not None and 0 <= p <= 1 for p in item[9])]
    prime_index = [i for i, item in enumerate(test) if all(p is not None and 0 <= p <= 1 for p in item[9])]
    if len(prime_fit) >= min_fit and len(prime_index) >= min_holdout:
        weights = fit_weights(np.asarray([item[9] for item in prime_fit]), np.asarray([item[5] for item in prime_fit]))
        results["reference_calibrated"]["versus_prime_blend"] = compare(
            pairs([test[i] for i in prime_index], calibrated[prime_index],
                  np.asarray([test[i][9] for i in prime_index]) @ weights), min_contracts=min_holdout)
    failures = {}
    for name, condition in (("expanding", 1), ("quieter", 0), ("unobserved", -1)):
        group = [(item, p) for item, p in zip(test, calibrated) if item[10] == condition]
        failures[name] = {"n": len(group),
                          "gaussian_direction_errors": sum((item[4] >= .5) != item[5] for item, _ in group),
                          "apex_direction_errors": sum((p >= .5) != item[5] for item, p in group)}
    scorecard = matched_scorecard(
        [item[0] for item in test], outcomes, cutoff,
        corrections={(item[0]["ticker"], item[1]): float(p) for item, p in zip(test, calibrated)},
        min_contracts=min_holdout)
    return {"version": VERSION, "status": "research_only", **counts, "matched_scorecard": scorecard, "error_counts_by_regime": failures,
            "market_cohort": dict(zip(("fit", "calibration", "holdout"), map(len, matched))),
            "microflow_cohort": dict(zip(("fit", "calibration", "holdout"), map(len, micro_cohort))),
            "models": results}
