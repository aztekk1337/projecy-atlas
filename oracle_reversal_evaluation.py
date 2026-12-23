"""Offline, chronological evaluation of sustained forecast flips, not settlement outcomes."""

import argparse
from collections import defaultdict
from datetime import timedelta
import json
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss, precision_recall_fscore_support
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from oracle_jsonl import utc
from oracle_leviathan import research_features
from oracle_microflow import research_vector as micro_features
from oracle_reversal import HORIZONS, Thresholds, VERSION

MARKET = ("Order-flow imbalance", "Cumulative volume delta", "Microprice deviation")


def eligible(rows, horizon, config=Thresholds(), study_leviathan=False, study_microflow=False,
             study_prereversal=False, extended=False):
    """Choose at most one matched observation per contract to avoid overlapping labels."""
    groups = defaultdict(list)
    for row in rows:
        if row.get("radar_version") == VERSION:
            groups[row["ticker"]].append(row)
    for group in groups.values():
        ordered = sorted(group, key=lambda row: row["stamp"])
        for i, row in enumerate(ordered):
            if row["origin"] not in ("YES", "NO") or row["velocity"] is None:
                continue
            issued = utc(row["as_of"])
            boundary = issued + timedelta(seconds=horizon)
            if boundary >= utc(row["close"]):
                break
            window = []
            endpoint = None
            previous = row
            for next_row in ordered[i + 1:]:
                if (next_row["stamp"] - previous["stamp"] > config.maximum_gap
                        or not 0 < next_row["stamp"] - previous["stamp"]
                        or not timedelta(0) < utc(next_row["as_of"]) - utc(previous["as_of"])
                        <= timedelta(seconds=config.maximum_gap)):
                    break
                if utc(next_row["as_of"]) > boundary:
                    endpoint = next_row
                    break
                window.append(next_row)
                previous = next_row
            # A missing tail cannot establish a negative label.
            if endpoint is None or not window:
                continue
            flip = next((point for point in window if point["dominant"] != row["origin"]
                         and point["event"] == "confirmed"), None)
            sign = 1 if row["origin"] == "YES" else -1
            x = [sign * (row["probability_yes"] - .5), sign * row["velocity"],
                 sign * (row["acceleration"] or 0.), row["cusum"]]
            book = row["measured"]
            for name in MARKET:
                value = book.get(name)
                x.extend((sign * value if value is not None else 0., float(value is not None)))
            if study_leviathan:
                flow = research_features(row, issued.timestamp())
                if flow is None:
                    continue
                x.extend(flow)
            if study_microflow:
                micro = micro_features(row, issued.timestamp())
                if micro is None:
                    continue
                x.extend(micro)
            pre = row.get("pre_reversal") or {}
            bocpd = row.get("bocpd") or {}
            if study_prereversal:
                score = pre.get("score")
                signed = pre.get("signed")
                change = bocpd.get("changepoint_probability")
                collapse = bocpd.get("run_length_collapse")
                x.extend((
                    sign * (signed if signed is not None else 0.),
                    float(score) if score is not None else 0.,
                    float(change) if change is not None else 0.,
                    float(collapse) if collapse is not None else 0.,
                    float(score is not None),
                ))
            crossing = int(sign * (row["probability_yes"] - .5) <= 0)
            lead = (utc(flip["as_of"]) - issued).total_seconds() if flip else None
            warning = next((point for point in window if point.get("event") == "warning"), None)
            warning_lead = (utc(warning["as_of"]) - issued).total_seconds() if warning else None
            payload = (issued, boundary, x, int(flip is not None), crossing, lead)
            if extended:
                yield payload + (warning_lead, float(pre.get("score") or 0.),
                                 int(row.get("event") == "warning" or bool(pre.get("early_warning"))))
            else:
                yield payload
            break


def evaluate(rows, horizon, holdout, min_train=80, min_calibration=40, min_test=100, study_leviathan=False, study_microflow=False, study_prereversal=False):
    if horizon not in HORIZONS:
        raise ValueError("Unsupported reversal horizon")
    dataset = sorted(eligible(rows, horizon, study_leviathan=study_leviathan, study_microflow=study_microflow,
                              study_prereversal=study_prereversal, extended=True), key=lambda row: row[0])
    pre = [row for row in dataset if row[1] < holdout]
    test = [row for row in dataset if row[0] >= holdout]
    split = max(min_train, len(pre) * 2 // 3)
    calibration = pre[split:]
    fit = [row for row in pre[:split] if calibration and row[1] < calibration[0][0]]
    report = {"fit": len(fit), "calibration": len(calibration), "holdout": len(test), "horizon": horizon}
    if (len(fit) < min_train or len(calibration) < min_calibration or len(test) < min_test
            or any(len({row[3] for row in group}) < 2 for group in (fit, calibration, test))):
        return {"status": "insufficient_sample", **report}
    y = [row[3] for row in test]

    def scores(p):
        p = np.asarray(p)
        labels = p >= .5
        precision, recall, _, _ = precision_recall_fscore_support(y, labels, average="binary", zero_division=0)
        negative = np.asarray(y) == 0
        leads = [row[5] for row, predicted in zip(test, labels) if predicted and row[5] is not None]
        warning_leads = [row[6] for row, predicted in zip(test, labels) if predicted and row[6] is not None]
        bins = np.minimum(9, (p * 10).astype(int))
        return {"brier": brier_score_loss(y, p), "log_loss": log_loss(y, p, labels=[0, 1]),
                "accuracy": float(np.mean(labels == y)), "precision": float(precision), "recall": float(recall),
                "false_positive_rate": float(labels[negative].mean()), "miss_rate": float(1 - recall),
                "mean_true_positive_lead_seconds": float(np.mean(leads)) if leads else None,
                "mean_warning_lead_seconds": float(np.mean(warning_leads)) if warning_leads else None,
                "reliability": [{"bin": int(i), "n": int((bins == i).sum()),
                                 "mean_prediction": float(p[bins == i].mean()),
                                 "observed_rate": float(np.asarray(y)[bins == i].mean())} for i in np.unique(bins)]}

    methods = {"simple_crossing": scores([r[4] for r in test]),
               "pre_reversal_warning": scores([r[7] for r in test]),
               "early_warning_rule": scores([float(r[8]) for r in test])}
    variants = [("motion_only_ablation", 4), ("motion_and_flow", 10)]
    extra = 0
    if study_leviathan:
        extra += 0
        variants.append(("motion_flow_and_leviathan", len(fit[0][2]) - (3 if study_microflow else 0) - (5 if study_prereversal else 0)))
    if study_microflow:
        variants.append(("motion_flow_and_micro_candles", len(fit[0][2]) - (5 if study_prereversal else 0)))
    if study_prereversal:
        variants.append(("motion_flow_and_prereversal", len(fit[0][2])))
    for name, count in variants:
        model = make_pipeline(StandardScaler(), LogisticRegression(C=.1, max_iter=300))
        model.fit([row[2][:count] for row in fit], [row[3] for row in fit])
        calibration_x = model.decision_function([row[2][:count] for row in calibration]).reshape(-1, 1)
        calibrator = LogisticRegression(C=1.).fit(calibration_x, [row[3] for row in calibration])
        frozen = model.decision_function([row[2][:count] for row in test]).reshape(-1, 1)
        methods[name] = scores(calibrator.predict_proba(frozen)[:, 1])
    return {"status": "research_only", **report, "methods": methods}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("asset", choices=("BTC", "ETH", "SOL", "XRP"))
    parser.add_argument("--holdout-start", required=True)
    parser.add_argument("--prereversal", action="store_true")
    args = parser.parse_args()
    rows = []
    for path in sorted(args.directory.glob("reversal-samples-*.jsonl")):
        with path.open() as stream:
            for line in stream:
                if line.endswith("\n"):
                    row = json.loads(line)["data"]
                    if row["asset"] == args.asset:
                        rows.append(row)
    print(json.dumps([evaluate(rows, horizon, utc(args.holdout_start), study_prereversal=args.prereversal)
                      for horizon in HORIZONS], allow_nan=False))


if __name__ == "__main__":
    main()
