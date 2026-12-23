"""Versioned settlement challengers evaluated offline against finalized Kalshi results."""

import math

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from oracle_factors import REGISTRY_VERSION
from oracle_jsonl import utc
from oracle_leviathan import research_features
from oracle_quant_validation import compare

VERSION = "kalshi-multi-signal-v1"
BOOK_FIELDS = ("mid", "spread", "imbalance_5", "weighted_mid", "bid_depth_5", "ask_depth_5")
FLOW_FIELDS = ("observed_ofi_5s", "trade_intensity_5s", "signed_trade_volume_5s")


def capture(terms, quote, estimate, now):
    """Capture only same-contract observations available at the decision instant."""
    book = quote.get("research_book") or {}
    at = now.timestamp()
    if (quote.get("status") != "Live" or (quote.get("contract") or {}).get("ticker") != terms.ticker
            or not book or not at - 3 <= book["source"] <= book["received"] <= at):
        return None
    values = [book.get(field) for field in BOOK_FIELDS]
    if any(value is None or not math.isfinite(value) for value in values):
        return None
    return {
        "version": VERSION,
        "book_source": book["source"],
        "book_received": book["received"],
        **dict(zip(BOOK_FIELDS, values)),
        **{field: book.get(field) if book.get("flow_as_of", math.inf) <= at else None
           for field in FLOW_FIELDS},
        "reference_momentum": estimate.get("reference_momentum"),
    }


def vector(row):
    signals = row["multi_signal"]
    simulation = row.get("simulation") or {}
    target = float(row["target"])
    values = [
        row["probability_yes"], simulation.get("probability_yes"),
        (float(row["reference_price"]) - target) / target,
        (float(row["required_average"]) - target) / target,
        row["sigma_dollars_per_sqrt_second"] / target, row["observed_count"] / 60,
        *(signals[field] for field in BOOK_FIELDS), signals["reference_momentum"],
    ]
    if any(value is None or not math.isfinite(value) for value in values):
        return None
    for field in FLOW_FIELDS:
        value = signals[field]
        present = value is not None and math.isfinite(value)
        values.extend((math.copysign(math.log1p(abs(value)), value) if present else 0., float(present)))
    return values


# Frozen research inputs. The independent variant does not consume Kalshi prices,
# depth or trade flow. Missing measurements include an explicit availability bit.
REFERENCE_FACTORS = ("5-second return", "30-second return", "3-minute return",
                     "Short realized volatility", "Medium realized volatility", "Volatility regime",
                     "Bollinger position", "RSI", "MACD")
PREREVERSAL_FACTORS = ("Jump detection", "Lead-lag", "Coinbase momentum", "Kraken momentum",
                       "Price dispersion", "Trend agreement")


def factor_vector(row, excluded=(), names=REFERENCE_FACTORS):
    snapshot = row.get("factors") or {}
    measured = snapshot.get("measured", {}) if snapshot.get("version") == REGISTRY_VERSION else {}
    values = []
    for name in names:
        if name not in excluded:
            item = measured.get(name)
            values.extend((item["value"] if item else 0., float(item is not None)))
    bocpd = row.get("bocpd") or (row.get("pre_reversal") or {})
    if names is PREREVERSAL_FACTORS or names == REFERENCE_FACTORS + PREREVERSAL_FACTORS:
        score = bocpd.get("score")
        change = bocpd.get("changepoint_probability")
        values.extend((score if score is not None else 0., float(score is not None),
                       change if change is not None else 0., float(change is not None)))
    return values


def factor_challengers(training, holdout):
    """Paired fixed research variants for as-of inputs and group ablation."""
    def fit(include_market, extra_columns):
        train_x = [inputs[:6] + (inputs[6:] if include_market else []) + columns
                   for (inputs, _, _), columns in zip(training, extra_columns[0])]
        test_x = [inputs[:6] + (inputs[6:] if include_market else []) + columns
                  for (inputs, _, _, _), columns in zip(holdout, extra_columns[1])]
        estimator = make_pipeline(StandardScaler(), LogisticRegression(C=.1, max_iter=500))
        estimator.fit(train_x, [label for _, label, _ in training])
        return estimator.predict_proba(test_x)[:, 1]

    def columns(excluded=()):
        return ([factor_vector(row, excluded) for _, _, row in training],
                [factor_vector(row, excluded) for _, _, row, _ in holdout])

    return {
        "independent_reference_factors": fit(False, columns()),
        "market_informed_factors": fit(True, columns()),
        "independent_without_momentum": fit(False, columns(REFERENCE_FACTORS[:3])),
        "market_informed_prereversal_factors": fit(True, (
            [factor_vector(row, names=REFERENCE_FACTORS + PREREVERSAL_FACTORS) for _, _, row in training],
            [factor_vector(row, names=REFERENCE_FACTORS + PREREVERSAL_FACTORS) for _, _, row, _ in holdout])),
    }


def evaluate(rows, outcomes, holdout_start, min_train=150, min_test=100, study_factors=False, study_leviathan=False):
    """Compare fixed challengers on one asset/checkpoint with a predeclared cutoff."""
    train, holdout, seen = [], [], set()
    for row in sorted(rows, key=lambda item: utc(item["as_of"])):
        if study_factors and (row.get("factors") or {}).get("version") != REGISTRY_VERSION:
            continue
        signals = row.get("multi_signal") or {}
        ticker = row["ticker"]
        result = outcomes.get(ticker)
        if signals.get("version") != VERSION or not result or ticker in seen:
            continue
        at, close, settled = (utc(row["as_of"]), utc(row["close"]), utc(result["settled_at"]))
        if (result.get("source") != "Kalshi finalized market REST" or result.get("result") not in {"yes", "no"}
                or utc(result["close"]) != close or not at < close <= settled
                or not at.timestamp() - 3 <= signals["book_source"] <= signals["book_received"] <= at.timestamp()):
            continue
        if study_leviathan and research_features(row, at.timestamp()) is None:
            continue
        inputs = vector(row)
        if inputs is None:
            continue
        seen.add(ticker)
        label = int(result["result"] == "yes")
        if settled < holdout_start:
            train.append((inputs, label, row))
        elif at >= holdout_start:
            holdout.append((inputs, label, row, settled))
    summary = {"training_contracts": len(train), "holdout_contracts": len(holdout)}
    if len(train) < min_train or len(holdout) < min_test or len({item[1] for item in train}) < 2:
        return {**summary, "status": "insufficient_sample"}
    x, y, _ = zip(*train)
    models = {
        "regularized_logistic": make_pipeline(StandardScaler(), LogisticRegression(C=.1, max_iter=500)),
        "gradient_boosting": HistGradientBoostingClassifier(max_iter=60, max_leaf_nodes=7,
                                                           l2_regularization=10, early_stopping=False),
    }
    with threadpool_limits(limits=1):
        probabilities = {name: model.fit(x, y).predict_proba([item[0] for item in holdout])[:, 1]
                         for name, model in models.items()}
    probabilities["equal_weight_ensemble"] = np.mean(list(probabilities.values()), axis=0)
    if study_factors:
        with threadpool_limits(limits=1):
            probabilities.update(factor_challengers(train, holdout))
    if study_leviathan:
        groups = {"leviathan_cortex_baseline": (), "leviathan_volume": (0,),
                  "leviathan_order_flow": (1,), "leviathan_large_prints": (2,), "leviathan_all": (0, 1, 2)}
        with threadpool_limits(limits=1):
            for name, group in groups.items():
                def feature_row(item):
                    base, _, recorded, *_ = item
                    return [*base, *factor_vector(recorded),
                            *research_features(recorded, utc(recorded["as_of"]).timestamp(), group)]
                model = make_pipeline(StandardScaler(), LogisticRegression(C=.1, max_iter=500))
                model.fit([feature_row(item) for item in train], y)
                probabilities[name] = model.predict_proba([feature_row(item) for item in holdout])[:, 1]
    scores, calibration = {}, {}
    for model, estimates in probabilities.items():
        pairs = [{"ticker": row["ticker"], "as_of": utc(row["as_of"]).timestamp(),
                  "close": utc(row["close"]).timestamp(), "settled_at": settled.timestamp(),
                  "outcome": label, "candidate": probability}
                 for (_, label, row, settled), probability in zip(holdout, estimates)]
        baselines = {
            "kalshi_book_midpoint": [item[2]["multi_signal"]["mid"] for item in holdout],
            "conditional_gaussian": [item[2]["probability_yes"] for item in holdout],
            "historical_base_rate": [sum(y) / len(y)] * len(holdout),
            "random": [.5] * len(holdout),
            "simple_momentum": [float(momentum > 0) if (momentum := item[2]["multi_signal"].get("reference_momentum"))
                                else .5 for item in holdout],
            "student_t_monte_carlo": [item[2]["simulation"]["probability_yes"] for item in holdout],
            "index_relative_to_target": [float(float(item[2]["reference_price"]) >= float(item[2]["target"]))
                                         for item in holdout],
            "oracle_champion": [item[2].get("champion_probability") for item in holdout],
        }
        scores[model] = {name: compare(({**pair, "baseline": baseline} for pair, baseline in zip(pairs, values)
                                        if baseline is not None),
                                       min_contracts=min_test) for name, values in baselines.items()}
        bins = [[] for _ in range(10)]
        for pair in pairs:
            bins[min(9, int(pair["candidate"] * 10))].append(pair)
        calibration[model] = [
            {"bin_lower": index / 10, "n": len(group),
             "mean_probability": float(np.mean([pair["candidate"] for pair in group])),
             "observed_yes": float(np.mean([pair["outcome"] for pair in group]))}
            for index, group in enumerate(bins) if group
        ]
    return {**summary, "status": "evaluated_not_promoted", "models": scores, "calibration": calibration}
