"""Chronological selection and walk-forward evaluation on completed USD candles."""


import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from oracle_feed import MINUTE, STALE
from oracle_model import HORIZON, completed_closes, estimate, regimes

FEATURES = ["return_1", "return_5", "return_15", "volatility", "range", "volume"]
MIN_FIT = 40
MIN_EVALUATION = 20
REFIT_EVERY = 12


def features(candles, now):
    closes = completed_closes(candles.Close, now)
    aligned = candles.reindex(closes.index - MINUTE).set_axis(closes.index)
    log_close = np.log(closes)
    returns = log_close.diff()
    return pd.DataFrame({
        "close": closes,
        "regime": regimes(closes),
        "return_1": returns,
        "return_5": log_close.diff(5),
        "return_15": log_close.diff(15),
        "volatility": returns.rolling(30, min_periods=30).std(),
        "range": np.log(aligned.High / aligned.Low).rolling(5).mean(),
        "volume": np.log1p(aligned.Volume).diff(5),
    }).replace([np.inf, -np.inf], np.nan)


def training_samples(data):
    target_close = data.close.shift(-HORIZON)
    # Require the entire forecast window to contain completed contiguous bars.
    continuous = data.close.rolling(HORIZON + 1).count().shift(-HORIZON).eq(HORIZON + 1)
    candidates = data.loc[(data.index.minute % HORIZON == 0) & continuous].copy()
    realized_close = target_close.loc[candidates.index]
    candidates["outcome"] = (realized_close > candidates.close).astype(int)
    candidates["log_return"] = np.log(realized_close / candidates.close)
    return candidates.dropna(subset=[*FEATURES, "regime"])


def probabilities(train, rows):
    """Predict each candidate from only the supplied, already-resolved windows."""
    base = (train.outcome.sum() + 5) / (len(train) + 10)
    legacy = list(zip(train.regime, train.outcome))
    values = {
        "Base rate": np.full(len(rows), base),
        "Momentum regime": [estimate(legacy, regime)[0] for regime in rows.regime],
    }
    for strength in (0.1, 1.0):
        name = f"Regularized logistic ({strength:g})"
        if train.outcome.nunique() < 2:
            values[name] = values["Base rate"]
        else:
            model = make_pipeline(StandardScaler(), LogisticRegression(C=strength, max_iter=500))
            model.fit(train[FEATURES], train.outcome)
            values[name] = model.predict_proba(rows[FEATURES])[:, 1]
    return pd.DataFrame(values, index=rows.index)


def walk_forward(samples, offset, stop):
    batches = []
    for i in range(offset, stop, REFIT_EVERY):
        rows = samples.iloc[i:min(i + REFIT_EVERY, stop)]
        cutoff = rows.index[0] - HORIZON * MINUTE
        train = samples.loc[samples.index <= cutoff]
        batches.append(probabilities(train, rows))
    return pd.concat(batches)


def scores(predictions, outcomes):
    return pd.DataFrame({
        "Brier": predictions.sub(outcomes, axis=0).pow(2).mean(),
        "Accuracy": predictions.ge(0.5).eq(outcomes.astype(bool), axis=0).mean(),
    })


def analyze(candles, now):
    """Return the live forecast and a later evaluation that never chooses the model."""
    if candles.empty:
        return None, None, "No completed candles."
    data = features(candles, now)
    if data.empty:
        return None, None, "No completed candles."
    samples = training_samples(data)
    validation_start = int(len(samples) * 0.5)
    test_start = int(len(samples) * 0.75)
    if (validation_start < MIN_FIT or test_start - validation_start < MIN_EVALUATION
            or len(samples) - test_start < MIN_EVALUATION):
        return None, None, "Insufficient contiguous history for model selection and backtesting."

    validation = walk_forward(samples, validation_start, test_start)
    selection = scores(validation, samples.loc[validation.index, "outcome"])
    # In a tie, prefer the simpler candidate listed first.
    chosen = selection.Brier.idxmin()
    test = walk_forward(samples, test_start, len(samples))
    outcomes = samples.loc[test.index, "outcome"]
    comparison = scores(test, outcomes).loc[[chosen, "Momentum regime", "Base rate"]]
    comparison = comparison.loc[~comparison.index.duplicated()]
    report = {
        "candidate": chosen,
        "training": validation_start,
        "validation": len(validation),
        "holdout": len(test),
        "scores": comparison,
        "observations": pd.DataFrame({
            "forecast UTC": test.index,
            "target UTC": test.index + HORIZON * MINUTE,
            "probability up": test[chosen].to_numpy(),
            "outcome up": outcomes.to_numpy(),
        }),
    }

    at = data.index[-1]
    if now - at > STALE:
        return None, report, "Latest completed candle is stale."
    current = data.iloc[[-1]].dropna(subset=[*FEATURES, "regime"])
    if current.empty:
        return None, report, "Recent candles are incomplete or have zero volatility."
    current_probabilities = probabilities(samples, current).iloc[0]
    similar = samples.loc[samples.regime.eq(current.regime.iloc[0]), "log_return"]
    median_return = (similar if len(similar) >= 10 else samples.log_return).median()
    prediction = {
        "version": f"coinbase-walk-forward-v3 / {chosen}",
        "p_up": float(current_probabilities[chosen]),
        "predicted_usd": float(current.close.iloc[0] * np.exp(median_return)),
        "base_rate_up": float(current_probabilities["Base rate"]),
        "at": at.isoformat(),
        "target": (at + HORIZON * MINUTE).isoformat(),
        "reference": float(current.close.iloc[0]),
    }
    return prediction, report, ""
