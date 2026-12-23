"""Build a read-only Test Lab report from an authorized private collector archive."""

import argparse
import json
from pathlib import Path

from oracle_contract_service import ContractArchive
from oracle_jsonl import utc
from oracle_quant_capture import QuantArchive, RESEARCH_CHECKPOINTS
from oracle_quant_evaluation import settlement_report
from oracle_reversal import HORIZONS
from oracle_reversal_evaluation import evaluate


def report_for(directory, asset, holdout):
    archive, quant = ContractArchive(directory), QuantArchive(directory)
    outcomes = archive.settled()
    verified = {row["ticker"] for row in quant.forecasts.values()
                if row["asset"] == asset and row["ticker"] in outcomes and utc(row["as_of"]) >= holdout
                and outcomes[row["ticker"]].get("source") == "Kalshi finalized market REST"}
    samples = []
    for path in sorted(directory.glob("reversal-samples-*.jsonl")):
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                if line.endswith("\n"):
                    row = json.loads(line)["data"]
                    if row["asset"] == asset:
                        samples.append(row)
    return {"kind": "finalized", "asset": asset, "holdout_start": holdout.isoformat(),
            "real_contracts": len(verified),
            "settlement": {checkpoint: settlement_report(quant, archive, asset, checkpoint, holdout)
                           for checkpoint in RESEARCH_CHECKPOINTS},
            "reversal": [evaluate(samples, horizon, holdout) for horizon in HORIZONS],
            "microflow_reversal": [evaluate(samples, horizon, holdout, study_microflow=True) for horizon in HORIZONS],
            "leviathan_reversal": [evaluate(samples, horizon, holdout, study_leviathan=True)
                                   for horizon in (5, 10, 15, 30, 60)],
            "prereversal": [evaluate(samples, horizon, holdout, study_prereversal=True)
                            for horizon in HORIZONS]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("asset", choices=("BTC", "ETH", "SOL", "XRP"))
    parser.add_argument("--holdout-start", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    from threadpoolctl import threadpool_limits

    with threadpool_limits(limits=1):
        report = report_for(args.directory, args.asset, utc(args.holdout_start))
    args.output.write_text(json.dumps(report, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
