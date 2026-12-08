"""Collect contract features and immutable checkpoint forecasts on the Atlas host."""

from collections import defaultdict
from datetime import timedelta
import os
from pathlib import Path
import time
from threading import Thread
from urllib.error import HTTPError

from market_streams import decimal, retry_after
from oracle_contract_data import BenchmarkStream, official_terms, settlement
from oracle_contract_model import CHECKPOINTS, checkpoint, features, train
from oracle_feed import ASSETS
from oracle_jsonl import Journal, utc, utc_now


class ContractArchive:
    def __init__(self, root):
        root = Path(root)
        root.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.samples = Journal(root / "kalshi-inputs.jsonl")
        self.settlements = Journal(root / "kalshi-settlements.jsonl")
        self.forecasts = Journal(root / "kalshi-forecasts.jsonl")
        self.resolve_offset = 0

    def inputs(self, terms, now, fields):
        key = f"{terms.ticker}:{int(fields[0] // 10)}"
        self.samples.put(key, {**terms.as_record(), "as_of": now, "features": fields,
                               "source": "Authorized CF Benchmarks + Kalshi ticker"})

    def save_forecast(self, terms, now, fields, model, probability):
        level = checkpoint(fields[0])
        if level is None or not terms.opened <= now < terms.closes or utc_now() >= terms.closes:
            return None
        key = f"{terms.ticker}:{level}m"
        inserted = self.forecasts.put(key, {**terms.as_record(), "id": key, "as_of": now,
                                            "checkpoint": level, "probability_yes": probability,
                                            "model_version": model.version})
        return key if inserted else None

    def resolve(self, now, get_settlement=settlement, limit=4):
        candidates = {}
        for row in self.samples.values():
            if now >= utc(row["close"]):
                candidates[row["ticker"]] = row
        done = {row["ticker"] for row in self.settlements.values()}
        pending = sorted(set(candidates) - done, key=lambda key: candidates[key]["close"])
        if not pending:
            return
        offset = self.resolve_offset % len(pending)
        selected = (pending[offset:] + pending[:offset])[:limit]
        self.resolve_offset = offset + len(selected)
        for ticker in selected:
            candidate = candidates[ticker]
            try:
                result = get_settlement(ticker)
            except HTTPError as exc:
                if exc.code == 404:
                    continue
                raise
            if not result:
                continue
            terms = official_terms(candidate["asset"], {**result, "floor_strike": result["target"]})
            if (terms is None or terms.as_record() != {key: candidate[key] for key in terms.as_record()}
                    or utc(result["settled_at"]) > now
                    or (decimal(result["settlement_index"]) >= terms.target) != (result["result"] == "yes")):
                continue
            # Persist the official market result and reported index, never a local estimate.
            self.settlements.put(ticker, {**result, "close": terms.closes.isoformat()})

    def settled(self):
        return {row["ticker"]: row for row in self.settlements.values()}

    def performance(self, asset):
        outcomes = self.settled()
        summary = defaultdict(lambda: {"Verified": 0, "Correct": 0, "Brier sum": 0.})
        for row in self.forecasts.values():
            result = outcomes.get(row["ticker"])
            if row["asset"] != asset or not result:
                continue
            cell = summary[(row["checkpoint"], row["model_version"])]
            y = result["result"] == "yes"
            p = row["probability_yes"]
            cell["Verified"] += 1
            cell["Correct"] += int((p >= .5) == y)
            cell["Brier sum"] += (p - y) ** 2
        return [{"Minutes": minutes, "Model": version, "Verified": item["Verified"],
                 "Accuracy": item["Correct"] / item["Verified"],
                 "Brier": item["Brier sum"] / item["Verified"]}
                for (minutes, version), item in sorted(summary.items(), reverse=True)]


def publishable(archive, terms, ticks, quote, now, model):
    vector = features(terms, ticks, quote.get("volume_observation"), now)
    if vector is None:
        return None, None
    if archive:
        archive.inputs(terms, now, vector)
    p = model.probability(vector) if model else None
    identity = archive.save_forecast(terms, now, vector, model, p) if archive and p is not None else None
    return p, identity


class ContractWorker:
    def __init__(self, archive, market, benchmark):
        self.archive, self.market, self.benchmark = archive, market, benchmark
        self.models = {}
        self.last_sample = {}
        self.retrain_at = 0.
        self.resolve_at = 0.

    def cycle(self, now):
        if time.monotonic() >= self.resolve_at:
            self.resolve_at = time.monotonic() + 60
            try:
                self.archive.resolve(now)
            except HTTPError as exc:
                if exc.code == 429:
                    self.resolve_at = time.monotonic() + retry_after(
                        exc.headers.get("Retry-After") if exc.headers else None
                    )
                print(f"Oracle contract settlement HTTP {exc.code}", flush=True)
        if time.monotonic() >= self.retrain_at:
            examples, outcomes = self.archive.samples.values(), self.archive.settled()
            self.models = {asset: train(examples, outcomes, asset) for asset in ASSETS}
            self.retrain_at = time.monotonic() + 300
        for asset in ASSETS:
            quote = self.market.view(asset)
            terms = official_terms(asset, quote.get("contract"))
            if terms is None:
                continue
            bucket = terms.ticker, int((terms.closes - now).total_seconds() // 10)
            # Attempt each second until that bucket has the required inputs.
            if self.last_sample.get(asset) == bucket:
                continue
            ticks = self.benchmark.view(terms.index, now)
            vector = features(terms, ticks, quote.get("volume_observation"), now)
            if vector is not None:
                self.archive.inputs(terms, now, vector)
                model = self.models.get(asset)
                estimate = model.probability(vector) if model else None
                if estimate is not None:
                    self.archive.save_forecast(terms, now, vector, model, estimate)
                self.last_sample[asset] = bucket

    def run(self):
        while True:
            try:
                self.cycle(utc_now())
            except (OSError, ValueError, TypeError) as error:
                print(f"Oracle contract worker: {type(error).__name__}", flush=True)
            time.sleep(1)


def archive_path(get=os.environ.get):
    return (get("ATLAS_ORACLE_CONTRACT_DATA_DIR") or get("ATLAS_ORACLE_DATA_DIR")
            or get("ATLAS_DISCORD_STATE_DIR"))


def start_contract_worker(market, root, get=os.environ.get):
    if not market or not root or str(get("ATLAS_CFBENCHMARKS_AUTHORIZED", "")).lower().strip() != "true":
        return None
    key, pem = get("ATLAS_KALSHI_KEY_ID"), get("ATLAS_KALSHI_PRIVATE_KEY")
    if not key or not pem:
        return None
    stream = BenchmarkStream(key, pem).start()
    worker = ContractWorker(ContractArchive(root), market, stream)
    Thread(target=worker.run, name="oracle-contract-worker", daemon=True).start()
    return worker
