"""Evaluate versioned research observations on explicit later holdout dates."""

import argparse
import json

from oracle_apex_validation import evaluate as evaluate_apex
from oracle_contract_service import ContractArchive
from oracle_jsonl import utc
from oracle_model_scorecard import matched_scorecard
from oracle_prime_validation import evaluate as evaluate_prime
from oracle_multi_signal import evaluate as evaluate_multi_signal
from oracle_quant_adapter import LIVE_VERSION
from oracle_quant_capture import QuantArchive, RESEARCH_CHECKPOINTS, paired_quotes
from oracle_quant_quotes import evaluate
from oracle_quant_validation import compare


def settlement_report(quant, archive, asset, level, start):
    outcomes = archive.settled()
    all_rows = [row for row in quant.forecasts.values()
                if row["asset"] == asset and row["checkpoint"] == level
                and row["model_version"] == LIVE_VERSION and utc(row["as_of"]) >= start]
    attempts = {row["id"] for row in quant.coverage.values()
                if row["asset"] == asset and row["checkpoint"] == level
                and row["model_version"] == LIVE_VERSION and utc(row["as_of"]) >= start}
    attempts.update(row["id"] for row in all_rows)
    report = {"attempted": len(attempts), "forecasted": len(all_rows), "comparisons": {}}
    verified = [row for row in all_rows if row["ticker"] in outcomes]
    report["settled"] = len(verified)
    report["matched_scorecard"] = matched_scorecard(all_rows, outcomes, start)
    candidates = [row for row in quant.forecasts.values()
                  if row["asset"] == asset and row["checkpoint"] == level and row["model_version"] == LIVE_VERSION]
    try:
        report["apex"] = evaluate_apex(candidates, outcomes, start)
    except (ArithmeticError, ValueError) as error:
        report["apex"] = {"status": "research_fit_unavailable", "reason": type(error).__name__}
    report["multi_signal"] = evaluate_multi_signal(candidates, outcomes, start)
    report["leviathan"] = evaluate_multi_signal(candidates, outcomes, start, study_leviathan=True)
    report["factor_study"] = evaluate_multi_signal(candidates, outcomes, start, study_factors=True)
    report["prime_consensus"] = evaluate_prime(candidates, outcomes, start)
    if verified:
        hits = sum(row["low_90"] <= float(outcomes[row["ticker"]]["settlement_index"]) <= row["high_90"]
                   for row in verified)
        report["conditional_interval_coverage"] = hits / len(verified)
        report["calibration"] = []
        for lower in range(10):
            group = [row for row in verified if min(9, int(10 * row["probability_yes"])) == lower]
            if group:
                report["calibration"].append({"bin_lower": lower / 10, "n": len(group),
                    "mean_probability": sum(row["probability_yes"] for row in group) / len(group),
                    "observed_yes": sum(outcomes[row["ticker"]]["result"] == "yes" for row in group) / len(group)})
    prefixes = {"BTC": "KXBTC15M-", "ETH": "KXETH15M-", "SOL": "KXSOL15M-", "XRP": "KXXRP15M-"}
    training = [outcome["result"] == "yes" for ticker, outcome in outcomes.items()
                if ticker.startswith(prefixes[asset]) and utc(outcome["settled_at"]) < start]
    base = sum(training) / len(training) if len(training) >= 40 else None
    for baseline in ("champion_probability", "market_midpoint", "frozen_historical_base_rate"):
        paired = []
        for row in all_rows:
            outcome = outcomes.get(row["ticker"])
            value = base if baseline == "frozen_historical_base_rate" else row.get(baseline)
            if not outcome or value is None:
                continue
            paired.append({"ticker": row["ticker"], "as_of": utc(row["as_of"]).timestamp(),
                           "close": utc(row["close"]).timestamp(), "settled_at": utc(outcome["settled_at"]).timestamp(),
                           "outcome": int(outcome["result"] == "yes"), "candidate": row["probability_yes"],
                           "baseline": value})
        report["comparisons"][baseline] = compare(paired)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", help="Private Atlas collector storage directory")
    parser.add_argument("asset", choices=("BTC", "ETH", "SOL", "XRP"))
    parser.add_argument("--holdout-start", required=True, help="Predeclared UTC ISO cutoff")
    args = parser.parse_args()
    start = utc(args.holdout_start)
    quant, archive = QuantArchive(args.directory), ContractArchive(args.directory)
    quotes = quant.quotes.values()
    report = {"status": "research_not_promoted", "asset": args.asset, "holdout_start": start.isoformat(),
              "settlement": {level: settlement_report(quant, archive, args.asset, level, start)
                             for level in RESEARCH_CHECKPOINTS},
              "midpoint": {horizon: evaluate(paired_quotes(quotes, args.asset, horizon), horizon=horizon,
                                             holdout_start=start.timestamp())
                           for horizon in (1, 5, 10, 30, 60)}}
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
