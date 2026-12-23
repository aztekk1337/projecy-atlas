"""Collect contract features and immutable checkpoint forecasts on the Atlas host."""

from collections import defaultdict
from datetime import timedelta
import os
import time
import socket
from urllib.error import HTTPError
from oracle_sql_archive import SqlArchive, journal
from oracle_storage import temporary_oracle_directory

from market_streams import decimal, retry_after
from oracle_btc_pick import BtcPicks, in_lock_window
from oracle_confirmed_calls import ConfirmedCalls, MIN_OBSERVATION, CUTOFF
from oracle_contract_data import official_terms, settlement
from oracle_contract_model import CHECKPOINTS, checkpoint, features, train
from oracle_feed import ASSETS
from oracle_jsonl import utc, utc_now

SQL_SETTLEMENT_INTERVAL = 180
SQL_HEARTBEAT_INTERVAL = 60


def verified_settlement(candidate, result, now):
    if not result or utc(result["settled_at"]) > now:
        return None
    terms = official_terms(candidate["asset"], {**result, "floor_strike": result["target"]})
    if (terms is None or terms.as_record() != {key: candidate[key] for key in terms.as_record()}
            or (decimal(result["settlement_index"]) >= terms.target) != (result["result"] == "yes")):
        return None
    return {**result, "close": terms.closes.isoformat()}


class ContractArchive:
    def __init__(self, root):
        self.sql = root if isinstance(root, SqlArchive) else None
        self.samples = journal(root, "kalshi-inputs.jsonl")
        self.settlements = journal(root, "kalshi-settlements.jsonl")
        self.forecasts = journal(root, "kalshi-forecasts.jsonl")
        self.experiments = journal(root, "kalshi-coinbase-research.jsonl")
        self.resolve_offset = 0
        self.sampled = {}
        self.btc_picks = BtcPicks(root)
        self.confirmed_calls = ConfirmedCalls(root)
        from oracle_decision_log import DecisionLog
        from oracle_scalp_research import ScalpResearch
        self.decision_log = DecisionLog(root)
        self.scalp = ScalpResearch(root)

    def inputs(self, terms, now, fields):
        data = {**terms.as_record(), "as_of": now, "features": fields,
                "source": "Authorized CF Benchmarks + Kalshi ticker"}
        if self.sql:
            # One optional training row per contract. Rotate the sampling phase
            # so the retained observations aren't all from the same horizon.
            slot = int(terms.closes.timestamp() // 900) % len(CHECKPOINTS)
            if self.sampled.get(terms.asset) == terms.ticker or checkpoint(fields[0]) != CHECKPOINTS[slot]:
                return
            self.sql.record_sample(f"{terms.ticker}:compact-v1", data)
            self.sampled[terms.asset] = terms.ticker
        else:
            self.samples.put(f"{terms.ticker}:{int(fields[0] // 10)}", data)

    def save_forecast(self, terms, now, fields, model, probability):
        level = checkpoint(fields[0])
        if level is None or not terms.opened <= now < terms.closes or utc_now() >= terms.closes:
            return None
        key = f"{terms.ticker}:{level}m"
        inserted = self.forecasts.put(key, {**terms.as_record(), "id": key, "as_of": now,
                                            "checkpoint": level, "probability_yes": probability,
                                            "model_version": model.version})
        return key if inserted else None

    def resolve(self, now, get_settlement=settlement, limit=4, shadow=()):
        if self.sql:
            candidates = {row["ticker"]: row for row in self.sql.pending_settlements(now)}
            pending = list(candidates)
        else:
            candidates = {}
            for row in (*self.btc_picks.contracts.values(), *self.confirmed_calls.contracts.values(),
                        *self.scalp.entries.values(), *shadow, *self.experiments.values(),
                        *self.samples.values(), *self.forecasts.values()):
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
            verified = verified_settlement(candidate, result, now)
            if verified:
                self.settlements.put(ticker, verified)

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
    if archive and not archive.sql:
        archive.inputs(terms, now, vector)
    p = model.probability(vector) if model else None
    identity = archive.save_forecast(terms, now, vector, model, p) if archive and p is not None else None
    return p, identity


class ContractWorker:
    def __init__(self, archive, market, benchmark, quant=None, capture_books=False, proxy_feed=None):
        self.archive, self.market, self.benchmark = archive, market, benchmark
        self.quant = quant
        self.proxy_feed = proxy_feed
        self.capture_books = capture_books
        self.previous_estimates = {}
        self.previous_books = {}
        self.models = {}
        self.reversal = None
        self.microflow = False
        self.spot = {}
        self.last_sample = {}
        self.retrain_at = 0.
        self.resolve_at = 0.
        self.ledger = None
        self.worker_id = "kalshi:" + (os.environ.get("ATLAS_ORACLE_WORKER_ID") or socket.gethostname())
        self.started_at = utc_now()
        self.heartbeat_at = float("-inf")
        self.last_fresh = {}

    def cycle(self, now):
        if time.monotonic() >= self.resolve_at:
            self.resolve_at = time.monotonic() + (SQL_SETTLEMENT_INTERVAL if self.archive.sql else 60)
            try:
                self.archive.resolve(now, limit=12 if self.archive.sql else 4,
                                     shadow=self.quant.forecasts.values() if self.quant and not self.archive.sql else ())
            except OSError as exc:
                if not isinstance(exc, HTTPError):
                    print(f"Oracle contract settlement storage: {type(exc).__name__}", flush=True)
                elif exc.code == 429:
                    self.resolve_at = time.monotonic() + retry_after(
                        exc.headers.get("Retry-After") if exc.headers else None
                    )
                if isinstance(exc, HTTPError):
                    print(f"Oracle contract settlement HTTP {exc.code}", flush=True)
        if time.monotonic() >= self.retrain_at:
            self.retrain_at = time.monotonic() + 300
            try:
                examples, outcomes = self.archive.samples.values(), self.archive.settled()
            except OSError:
                print("Oracle model refresh: archive unavailable", flush=True)
            else:
                self.models = {asset: train(examples, outcomes, asset) for asset in ASSETS}
        for asset in ASSETS:
            quote = self.market.view(asset, now.timestamp())
            if self.spot:
                from oracle_prereversal import attach_spot
                attach_spot(quote, asset, now.timestamp(), self.spot)
            terms = official_terms(asset, quote.get("contract"))
            if terms is None:
                continue
            seconds = (terms.closes - now).total_seconds()
            bucket = terms.ticker, int(seconds // 10)
            if (self.last_sample.get(asset) == bucket and not self.quant
                    and not self.proxy_feed and not self.reversal):
                continue
            ticks = (self.benchmark.view(terms.index, now) if self.benchmark is not None
                     else self.market.reference_ticks(terms.index, now))
            if not ticks and self.proxy_feed is not None:
                from oracle_coinbase_proxy import proxy_forecast, save_proxy
                try:
                    if checkpoint(seconds) is not None:
                        snapshot = self.proxy_feed.latest(asset)
                        estimate = proxy_forecast(terms, snapshot, now)
                        if estimate:
                            save_proxy(self.archive, terms, now, checkpoint(seconds), estimate)
                except (ValueError, OSError, TypeError) as error:
                    print(f"Oracle Coinbase experiment {asset}: {type(error).__name__}", flush=True)
            if self.microflow:
                from oracle_quant_capture import research_checkpoint

                if self.reversal or self.quant and research_checkpoint(seconds) is not None:
                    try:
                        micro = self.market.micro_view(terms.ticker, now.timestamp())
                        if micro:
                            quote["microflow"] = {field: micro[field] for field in ("source", "version", "features")}
                    except (ArithmeticError, AttributeError, KeyError, TypeError, ValueError) as error:
                        print(f"Oracle Micro-Flow {asset}: {type(error).__name__}", flush=True)
            if self.reversal:
                try:
                    self.reversal.record(terms, ticks, quote, now)
                except (OSError, KeyError, TypeError, ValueError, ArithmeticError) as error:
                    print(f"Oracle Reversal Radar {asset}: {type(error).__name__}", flush=True)
            volume = quote.get("volume_observation")
            vector = features(terms, ticks, volume, now)
            model = self.models.get(asset)
            estimate = model.probability(vector) if model and vector is not None else None
            if vector is not None:
                self.last_fresh[asset] = now
            if self.last_sample.get(asset) != bucket and vector is not None:
                if estimate is not None:
                    self.archive.save_forecast(terms, now, vector, model, estimate)
                try:
                    self.archive.inputs(terms, now, vector)
                except OSError:
                    print(f"Oracle training sample {asset}: archive unavailable", flush=True)
                self.last_sample[asset] = bucket
            if self.quant:
                try:
                    usable = (estimate is not None and volume is not None
                              and volume.get("received", float("inf")) <= now.timestamp()
                              and all(tick["received"] <= now.timestamp() for tick in ticks))
                    self.quant.record(terms, ticks, quote, now, estimate if usable else None)
                    if self.capture_books:
                        ticker, previous, observed = self.previous_estimates.get(asset, (None, None, None))
                        if ticker != terms.ticker or observed is None or now.timestamp() - observed > 2:
                            previous, observed = None, None
                        grid = int(now.timestamp())
                        if quote.get("status") != "Live":
                            self.previous_books.pop(asset, None)
                            continue
                        current = quote.get("research_book")
                        prior_ticker, prior = self.previous_books.get(asset, (None, None))
                        available = [item for item in (prior if prior_ticker == terms.ticker else None, current)
                                     if item and item["received"] <= grid]
                        sample = max(available, key=lambda item: item["received"]) if available else None
                        self.quant.record_quote(terms, {"research_book": sample}, ticks, now, previous, observed)
                        if current:
                            self.previous_books[asset] = (terms.ticker, current)
                        if usable:
                            self.previous_estimates[asset] = (terms.ticker, estimate, utc_now().timestamp())
                except (OSError, ValueError, TypeError, KeyError) as error:
                    print(f"Atlas Quant capture {asset}: {type(error).__name__}", flush=True)

    def run_btc_picks(self):
        """Keep the lock window independent of settlement requests and model training."""
        while True:
            try:
                now = utc_now()
                quote = self.market.view("BTC", now.timestamp())
                terms = official_terms("BTC", quote.get("contract"))
                if terms:
                    ticks = (self.market.reference_ticks(terms.index, now)
                             if in_lock_window(terms.closes, now) else ())
                    self.archive.btc_picks.observe(terms, ticks, now)
            except (OSError, ValueError, TypeError, KeyError) as error:
                print(f"Oracle BTC lock: {type(error).__name__}", flush=True)
            time.sleep(1)

    def run_confirmed_calls(self):
        """Independent of model training and REST settlement requests."""
        while True:
            try:
                now = utc_now()
                quote = self.market.view("BTC", now.timestamp())
                if self.spot:
                    from oracle_prereversal import attach_spot
                    attach_spot(quote, "BTC", now.timestamp(), self.spot)
                terms = official_terms("BTC", quote.get("contract"))
                if terms:
                    ticks = (self.market.reference_ticks(terms.index, now)
                             if terms.opened + MIN_OBSERVATION <= now < terms.closes - CUTOFF else ())
                    reason = self.archive.confirmed_calls.observe(terms, ticks, quote, now)
                    self.archive.decision_log.sample(terms.ticker, now, reason)
                else:
                    self.archive.confirmed_calls.streak = None
                    self.archive.decision_log.sample(None, now, "No verified BTC contract")
            except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as error:
                self.archive.confirmed_calls.streak = None
                self.archive.decision_log.sample(None, utc_now(), "Collector or storage error")
                print(f"Oracle confirmed call: {type(error).__name__}", flush=True)
            time.sleep(1)

    def run_scalp(self):
        # Shared research ledger, independent of the browser and strict locks.
        while True:
            try:
                now = utc_now()
                quote = self.market.view("BTC", now.timestamp())
                terms = official_terms("BTC", quote.get("contract"))
                ticks = self.market.reference_ticks(terms.index, now) if terms and (terms.closes - now).total_seconds() <= 300 else ()
                self.archive.scalp.observe(terms, ticks, quote, now)
            except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as error:
                self.archive.scalp.streak = self.archive.scalp.reverse = None
                print(f"Oracle scalp research: {type(error).__name__}", flush=True)
            time.sleep(1)

    def run(self):
        while True:
            try:
                now = utc_now()
                self.cycle(now)
                if self.ledger and time.monotonic() - self.heartbeat_at >= SQL_HEARTBEAT_INTERVAL:
                    self.heartbeat_at = time.monotonic()
                    healthy = sum(0 <= (now - at).total_seconds() < 20 for at in self.last_fresh.values())
                    self.ledger.heartbeat(self.worker_id, self.started_at, healthy)
            except (OSError, ValueError, TypeError) as error:
                print(f"Oracle contract worker: {type(error).__name__}", flush=True)
            time.sleep(1)


def local_archive_path(get=os.environ.get):
    return (temporary_oracle_directory(get) or get("ATLAS_ORACLE_CONTRACT_DATA_DIR") or get("ATLAS_ORACLE_DATA_DIR")
            or get("ATLAS_DISCORD_STATE_DIR"))


def archive_path(get=os.environ.get):
    local = local_archive_path(get)
    dsn = None if temporary_oracle_directory(get) else get("ATLAS_ORACLE_DATABASE_URL")
    return SqlArchive(dsn, str(local) if local else None) if dsn else local


def start_spot_streams(get=os.environ.get):
    streams = {}
    if str(get("ATLAS_LEVIATHAN_SHADOW", "")).strip().lower() != "true":
        return streams
    try:
        if str(get("ATLAS_COINBASE_AUTHORIZED", "")).strip().lower() == "true":
            from market_streams import CoinbaseStream
            streams["Coinbase"] = CoinbaseStream(volume=True).start()
        if str(get("ATLAS_KRAKEN_AUTHORIZED", "")).strip().lower() == "true":
            from market_streams import KrakenTradeStream
            streams["Kraken"] = KrakenTradeStream().start()
    except (OSError, ValueError, TypeError):
        print("Oracle spot trade streams unavailable.", flush=True)
    return streams


def start_contract_worker(market, root, get=os.environ.get, feed=None, ledger=None):
    if not market or not root:
        return None
    quant = None
    if str(get("ATLAS_QUANT_SHADOW_AUTHORIZED", "")).strip().lower() == "true":
        from oracle_quant_capture import QuantArchive
        quant = QuantArchive(root)
    capture_books = str(get("ATLAS_QUANT_BOOK_RECORDING_AUTHORIZED", "")).strip().lower() == "true"
    proxy = feed if str(get("ATLAS_COINBASE_CONTRACT_RESEARCH", "")).strip().lower() == "true" else None
    worker = ContractWorker(ContractArchive(root), market, None, quant, capture_books, proxy)
    worker.ledger = ledger
    if local_archive_path(get) and str(get("ATLAS_REVERSAL_RECORD_AUTHORIZED", "")).strip().lower() == "true":
        from oracle_reversal import ReversalRecorder

        worker.reversal = ReversalRecorder(local_archive_path(get))
    worker.microflow = str(get("ATLAS_MICROFLOW_SHADOW", "")).strip().lower() == "true"
    worker.spot = start_spot_streams(get)
    worker.archive.confirmed_calls.streams = worker.spot
    if worker.reversal:
        worker.reversal.streams = worker.spot
    from atlas_worker import supervise_worker

    supervise_worker("oracle-contract-worker", worker.run)
    if quant:
        supervise_worker("oracle-btc-picks", worker.run_btc_picks)
    supervise_worker("oracle-confirmed-calls", worker.run_confirmed_calls)
    supervise_worker("oracle-decision-log", worker.archive.decision_log.run)
    if str(get("ATLAS_ORACLE_SCALP_ENABLED", "true")).strip().lower() == "true":
        supervise_worker("oracle-scalp-research", worker.run_scalp)
    return worker
