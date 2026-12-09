"""Offline candidates and diagnostics. No production model promotion."""

import math

import numpy as np

from oracle_quant_math import _inputs


def block_bootstrap(spot, strike, seconds, history, *, observed=0, observed_sum=0.,
                    precision=2, block=10, paths=2048, seed=31):
    """Resample contiguous price increments; historical inputs must precede issuance."""
    increments = np.asarray(history, dtype=float)
    if (increments.ndim != 1 or not np.isfinite(increments).all() or block < 2
            or len(increments) < 4 * block or not 100 <= paths <= 10000):
        raise ValueError("insufficient historical increments or invalid simulation settings")
    sigma = increments.std()
    times, threshold = _inputs(spot, strike, seconds, observed, observed_sum, sigma, precision, 0)
    weights = np.clip(seconds - np.arange(1, seconds + 1) + 1, 0, len(times)) / 60
    rng = np.random.default_rng(seed)
    reported = []
    for offset in range(0, paths, 128):
        starts = rng.integers(0, len(increments) - block + 1,
                             size=(min(128, paths - offset), math.ceil(seconds / block)))
        indices = (starts[..., None] + np.arange(block)).reshape(len(starts), -1)[:, :seconds]
        reported.extend((observed_sum + len(times) * spot) / 60 + increments[indices] @ weights)
    values = np.asarray(reported)
    return {"probability_yes": float(np.mean(values >= threshold)),
            "index_interval_90": np.quantile(values, [.05, .95]).tolist(), "paths": paths}


def garch_variance(returns, omega, alpha, beta):
    """Filter GARCH(1,1) with parameters frozen from earlier training."""
    values = np.asarray(returns, dtype=float)
    if (values.ndim != 1 or len(values) < 2 or not np.isfinite(values).all()
            or not all(map(math.isfinite, (omega, alpha, beta)))
            or omega <= 0 or min(alpha, beta) < 0 or alpha + beta >= 1):
        raise ValueError("invalid stationary GARCH inputs")
    variance = omega / (1 - alpha - beta)
    for change in values:
        variance = omega + alpha * change ** 2 + beta * variance
    return float(variance)


def har_rv_features(daily_variance):
    """HAR-RV lags from completed days only."""
    values = np.asarray(daily_variance, dtype=float)
    if values.ndim != 1 or len(values) < 22 or not np.isfinite(values).all() or np.any(values < 0):
        raise ValueError("need 22 completed positive or zero daily variances")
    return np.array([values[-1], values[-5:].mean(), values[-22:].mean()])


def kalman_level(prices, process_variance, observation_variance):
    """Causal scalar local-level filter; return the last level and posterior variance."""
    values = np.asarray(prices, dtype=float)
    if (values.ndim != 1 or not len(values) or not np.isfinite(values).all()
            or not all(map(math.isfinite, (process_variance, observation_variance)))
            or min(process_variance, observation_variance) <= 0):
        raise ValueError("invalid Kalman inputs")
    level, variance = values[0], observation_variance
    for price in values[1:]:
        prior = variance + process_variance
        gain = prior / (prior + observation_variance)
        level += gain * (price - level)
        variance = (1 - gain) * prior
    return float(level), float(variance)


def bayesian_probability(prior, likelihood_ratio):
    """Update a prior with an independently estimated likelihood ratio."""
    if not math.isfinite(likelihood_ratio) or likelihood_ratio <= 0 or not 0 < prior < 1:
        raise ValueError("invalid Bayesian inputs")
    odds = prior / (1 - prior)
    return 1 / (1 + 1 / (odds * likelihood_ratio))


def volatility_regime(variance, training_quantiles):
    """Classify using tercile boundaries frozen from the training window."""
    low, high = training_quantiles
    if not all(map(math.isfinite, (variance, low, high))) or not 0 <= low < high or variance < 0:
        raise ValueError("invalid volatility boundaries")
    return "low" if variance < low else "high" if variance > high else "middle"
