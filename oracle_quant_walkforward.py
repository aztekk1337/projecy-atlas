"""Purged inner selection with a later untouched midpoint holdout."""

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits


def fit_midpoint(kind, setting, train):
    x = np.array([row[0] for row in train])
    y = np.array([row[1] for row in train])
    if kind == "Ridge":
        estimator = make_pipeline(StandardScaler(), Ridge(alpha=setting))
    else:
        estimator = HistGradientBoostingRegressor(max_iter=60, max_leaf_nodes=setting,
                                                  l2_regularization=10, early_stopping=False)
    return estimator.fit(x, y)


def predict_midpoint(model, rows):
    x = np.array([row[0] for row in rows])
    return np.clip(x[:, 0] + model.predict(x), 0, 1)


def nested_midpoint(train, holdout):
    """Select on three chronological inner windows; score once on the outer window."""
    inner = []
    for start, stop in zip((.5, .65, .8), (.65, .8, 1.)):
        split, end = int(len(train) * start), int(len(train) * stop)
        validation = train[split:end]
        if not validation:
            continue
        training = [row for row in train[:split] if row[3] < validation[0][2]]
        if len(training) >= 20:
            inner.append((training, validation))
    if len(inner) < 3:
        return {"status": "insufficient_inner_folds"}
    candidates = (("Ridge", 1), ("Ridge", 10), ("Ridge", 50), ("Boosting", 5), ("Boosting", 9))
    with threadpool_limits(limits=1):
        residuals = {}
        for candidate in candidates:
            estimates = []
            for training, validation in inner:
                fit = fit_midpoint(*candidate, training)
                actual = np.array([row[0][0] + row[1] for row in validation])
                estimates.extend(actual - predict_midpoint(fit, validation))
            residuals[candidate] = np.array(estimates)
        chosen = min(candidates, key=lambda candidate: np.abs(residuals[candidate]).mean())
        lower, upper = np.quantile(residuals[chosen], [.05, .95])
        forecast = predict_midpoint(fit_midpoint(*chosen, train), holdout)
    actual = np.array([row[0][0] + row[1] for row in holdout])
    error = forecast - actual
    interval_low = np.clip(forecast + lower, 0, 1)
    interval_high = np.clip(forecast + upper, 0, 1)
    return {"status": "evaluated_not_promoted", "model_family": chosen[0], "setting": chosen[1],
            "inner_folds": len(inner), "mae_cents": float(100 * np.mean(np.abs(error))),
            "rmse_cents": float(100 * np.sqrt(np.mean(error ** 2))),
            "forecast_interval_90_coverage": float(np.mean((interval_low <= actual) & (actual <= interval_high))),
            "conformal_abs_residual_90": float(np.quantile(np.abs(residuals[chosen]), .9))}


def conformal_threshold(scores, alpha=.1):
    """Split-conformal quantile of nonconformity scores; None when the sample is tiny."""
    values = np.asarray([score for score in scores if score is not None], dtype=float)
    if values.size < 8:
        return None
    rank = min(values.size - 1, int(np.ceil((values.size + 1) * (1 - alpha)) - 1))
    return float(np.partition(values, rank)[rank])
