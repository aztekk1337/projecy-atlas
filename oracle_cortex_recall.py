"""Build a bounded private Cortex Recall index using observable source and receipt clocks."""

from collections import defaultdict, deque
from dataclasses import asdict
import argparse
import json
from pathlib import Path
from math import isfinite

from oracle_cortex_research import ProbabilityTick, RecallExample, sustained_flip
from oracle_jsonl import utc
from oracle_reversal import HORIZONS, VERSION as RADAR_VERSION

EVENT = "opposite55-3s-exact-window-v1"
MAX_EXAMPLES = 12000
LEVELS = (890, 600, 300, 180, 90, 60, 30)


def features(reading):
    velocity = reading.get("velocity")
    probability = reading.get("probability_yes")
    if velocity is None or probability is None or not all(map(isfinite, (velocity, probability))):
        return None
    return {"probability_distance": abs(probability - .5), "velocity": velocity}


def examples_from(rows):
    grouped = defaultdict(list)
    for row in rows:
        if row.get("radar_version") == RADAR_VERSION:
            grouped[row["ticker"], row["model_version"]].append(row)
    for (ticker, model), group in grouped.items():
        group.sort(key=lambda row: row["stamp"])
        # Reject ambiguous duplicate grid seconds. Hold source and receipt clocks
        # separately; the label clock is the receipt of the full window.
        points = defaultdict(list)
        close = utc(group[0]["close"]).timestamp()
        for row in group:
            stamp, observed = row["stamp"], utc(row["as_of"]).timestamp()
            p = row.get("probability_yes")
            if p is not None and isfinite(p) and 0 <= p <= 1 and 0 <= observed - stamp <= 3 and observed < close:
                points[int(stamp)].append((row, observed))
        for level in LEVELS:
            start = int(close) - level
            snapshot = points.get(start, [])
            if len(snapshot) != 1:
                continue
            row, observed = snapshot[0]
            measured = features(row)
            p = row["probability_yes"]
            side = "YES" if p >= .55 else "NO" if p <= .45 else None
            if not side or not measured:
                continue
            for horizon in HORIZONS:
                if start + horizon >= close:
                    continue
                slots = [points.get(i, []) for i in range(start, start + horizon + 1)]
                if any(len(slot) != 1 for slot in slots):
                    continue
                window = [slot[0] for slot in slots]
                arrivals = [arrived for _, arrived in window]
                if any(right <= left for left, right in zip(arrivals, arrivals[1:])):
                    continue
                ticks = [ProbabilityTick(ticker, start + i, item["probability_yes"], model)
                         for i, (item, _) in enumerate(window)]
                label = sustained_flip(ticks, start, horizon, side, max_gap=1, expires=close)
                if label is not None:
                    # Retain any network/worker delay in the label release time.
                    available = max(arrivals[-1], observed + horizon)
                    yield RecallExample(ticker, row["asset"], model, EVENT, side, horizon,
                                        close - observed, observed, available, measured, label)


def build(directory, asset, days):
    if not 1 <= days <= 14:
        raise ValueError("Choose between 1 and 14 UTC shards")
    examples = deque(maxlen=MAX_EXAMPLES)
    for file in sorted(directory.glob("reversal-samples-*.jsonl"))[-days:]:
        with file.open(encoding="utf-8") as stream:
            rows = (json.loads(line)["data"] for line in stream if line.endswith("\n"))
            examples.extend(examples_from(row for row in rows if row.get("asset") == asset))
    return {"kind": "cortex-recall-v1", "asset": asset, "examples": [asdict(row) for row in examples]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("asset", choices=("BTC", "ETH", "SOL", "XRP"))
    parser.add_argument("--days", default=7, type=int)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    report = build(args.directory, args.asset, args.days)
    pending = args.output.with_suffix(".tmp")
    pending.write_text(json.dumps(report, allow_nan=False, separators=(",", ":")) + "\n")
    pending.replace(args.output)
    print(f"Prepared {len(report['examples'])} private Cortex examples")


if __name__ == "__main__":
    main()
