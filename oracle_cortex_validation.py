"""Offline chronological Recall comparison against prior matched-stratum base rates."""

import argparse
import json
from pathlib import Path

from oracle_cortex_recall import MAX_EXAMPLES
from oracle_cortex_research import RecallExample, recall_flip
from oracle_jsonl import utc
from oracle_quant_validation import compare
from oracle_reversal import HORIZONS


def evaluate(examples, cutoff, limit=250):
    """Score one held-out observation per ticker and horizon, with bounded cost."""
    report = {}
    for horizon in HORIZONS:
        fit = [row for row in examples if row.horizon == horizon and row.label_available_at < cutoff]
        test = sorted((row for row in examples if row.horizon == horizon and row.observed_at >= cutoff),
                      key=lambda row: (row.observed_at, row.contract))
        pairs, seen = [], set()
        for row in test:
            if row.contract in seen:
                continue
            if len(seen) >= limit:
                break
            seen.add(row.contract)
            match = recall_flip(fit, contract=row.contract, asset=row.asset, model=row.model,
                                event_definition=row.event_definition, side=row.side, horizon=horizon,
                                seconds_remaining=row.seconds_remaining, asof=row.observed_at, features=row.features)
            if match is None:
                continue
            eligible = {}
            for old in fit:
                if ((old.model, old.asset, old.side, old.event_definition)
                        == (row.model, row.asset, row.side, row.event_definition)
                        and old.contract != row.contract
                        and abs(old.seconds_remaining - row.seconds_remaining) <= 30
                        and old.features.keys() >= row.features.keys()):
                    key = abs(old.seconds_remaining - row.seconds_remaining), old.observed_at
                    if old.contract not in eligible or key < eligible[old.contract][0]:
                        eligible[old.contract] = (key, old.flipped)
            if not eligible:
                continue
            baseline = sum(label for _, label in eligible.values()) / len(eligible)
            pairs.append({"ticker": row.contract, "as_of": row.observed_at,
                          "close": row.observed_at + horizon, "settled_at": row.label_available_at,
                          "outcome": int(row.flipped), "candidate": match["flip_frequency"], "baseline": baseline})
        report[horizon] = {"attempted": len(seen), "scored": len(pairs),
                           "coverage": len(pairs) / len(seen) if seen else None,
                           "versus_prior_frequency": compare(pairs)}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("--holdout-start", required=True)
    args = parser.parse_args()
    report = json.loads(args.index.read_text())
    if report.get("kind") != "cortex-recall-v1":
        parser.error("requires a Cortex Recall index")
    rows = [RecallExample(**item) for item in report["examples"][-MAX_EXAMPLES:]]
    print(json.dumps(evaluate(rows, utc(args.holdout_start).timestamp()), allow_nan=False))


if __name__ == "__main__":
    main()
