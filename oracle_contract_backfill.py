"""Replay authorized historical snapshots and fetch the official finalized labels."""

import argparse
import json
import os
from urllib.error import HTTPError

from live_data import SERIES
from oracle_contract_data import INDICES, official_terms, settlement
from oracle_contract_model import features, train
from oracle_contract_service import ContractArchive, archive_path
from oracle_jsonl import utc, utc_now


def replay(path, archive):
    labels = {}
    recorded = 0
    with open(path, encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            ticker = row["ticker"]
            if ticker not in labels:
                labels[ticker] = settlement(ticker)
            result = labels[ticker]
            if not result:
                continue
            asset = next((asset for asset, series in SERIES.items() if ticker.startswith(series + "-")), None)
            terms = official_terms(asset, {**result, "floor_strike": result["target"]})
            at = utc(row["as_of"])
            if (terms is None or INDICES[asset] != row["index"] or row["volume_ticker"] != ticker
                    or not terms.opened <= at < terms.closes or utc(result["settled_at"]) > utc_now()):
                continue
            vector = features(terms, row["ticks"], row["volume_observation"], at)
            if vector is not None:
                archive.inputs(terms, at, vector)
                recorded += 1
    archive.resolve(utc_now(), get_settlement=lambda ticker: labels.get(ticker), limit=len(labels))
    return recorded


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="JSONL of licensed CF ticks and point-in-time Kalshi ticker volume")
    args = parser.parse_args()
    path = archive_path()
    if not path or os.environ.get("ATLAS_CFBENCHMARKS_AUTHORIZED", "").lower().strip() != "true":
        raise SystemExit("Configure persistent contract storage and authorized CF history before replay.")
    archive = ContractArchive(path)
    try:
        count = replay(args.input, archive)
    except HTTPError as error:
        raise SystemExit(f"Kalshi history request failed (HTTP {error.code}). Retry later.") from None
    print(f"Historical input rows processed: {count}")
    examples, outcomes = archive.samples.values(), archive.settled()
    for asset in SERIES:
        result = train(examples, outcomes, asset)
        print(asset, json.dumps(result.scores) if result else "Unavailable: validation requirements not met")


if __name__ == "__main__":
    main()
