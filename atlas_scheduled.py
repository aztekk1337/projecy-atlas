"""Best-effort, read-only Kalshi research cycle for standard GitHub runners."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, ROUND_CEILING
import argparse
import json
import math
import os
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote as url_quote
from urllib.request import Request, urlopen

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from live_data import SERIES, kalshi_markets
from market_streams import KalshiStream
from oracle_contract_data import MARKETS, official_terms, settlement
from oracle_contract_service import verified_settlement
from oracle_factors import factor_snapshot
from oracle_jsonl import Journal, utc, utc_now
from oracle_quant_adapter import live_forecast, settlement_call

VERSION = "scheduled-kalshi-v1"
SIGNALS = ("momentum", "trend", "volatility", "mean_reversion", "book_imbalance",
           "strike_distance", "time_remaining")
MIN_TRAIN = 60
MIN_SCORES = 30


def quote_at(market, stream_quote, terms, now):
    event = stream_quote.get("event") or {}
    at = now.timestamp()
    if (stream_quote.get("status") == "Live"
            and (stream_quote.get("contract") or {}).get("ticker") == terms.ticker
            and event.get("source") is not None and event.get("received") is not None
            and at - 3 <= event["source"] <= event["received"] <= at):
        return stream_quote, "Kalshi WebSocket"
    if timedelta(0) <= now - utc(market["observed"]) <= timedelta(seconds=3):
        return market, "Kalshi REST snapshot"
    return {}, "Unavailable"


def read_book(ticker, fetch=urlopen):
    request = Request(MARKETS + url_quote(ticker, safe="") + "/orderbook?depth=5",
                      headers={"Accept": "application/json", "User-Agent": "AtlasOracle/1.0"})
    with fetch(request, timeout=5) as response:
        return parse_book(json.loads(response.read(256_000)))


def parse_book(payload):
    raw = payload["orderbook_fp"]

    def levels(side):
        return sorted((float(price), float(size)) for price, size in raw[side + "_dollars"]
                      if 0 < float(price) < 1 and 0 < float(size) < math.inf)

    yes, no = levels("yes"), levels("no")
    if not yes or not no:
        return {}
    yes_bid, yes_size = yes[-1]
    no_bid, no_size = no[-1]
    if yes_bid + no_bid > 1:
        return {}
    buy, sell = sum(size for _, size in yes[-5:]), sum(size for _, size in no[-5:])
    return {"yes_bid": yes_bid, "yes_ask": 1 - no_bid, "no_bid": no_bid, "no_ask": 1 - yes_bid,
            "yes_bid_size": yes_size, "yes_ask_size": no_size,
            "snapshot_imbalance": (buy - sell) / (buy + sell)}


def features_for(terms, ticks, quote, estimate, now):
    measured = factor_snapshot(terms, ticks, quote, estimate, now)["measured"]

    def value(name):
        return measured.get(name, {}).get("value")

    band = value("Bollinger position")
    reference_price = estimate.get("reference_price")
    return dict(momentum=value("30-second return"), trend=value("EMA alignment"),
                volatility=value("EWMA volatility"), mean_reversion=.5 - band if band is not None else None,
                book_imbalance=quote.get("snapshot_imbalance", value("Five-level imbalance")),
                strike_distance=(reference_price / float(terms.target) - 1) if reference_price is not None else None,
                time_remaining=(terms.closes - now).total_seconds())


def available_outcome(row, outcomes, now):
    result = outcomes.get(row["ticker"])
    if result and utc(result["settled_at"]) < now:
        return int(result["result"] == "yes")
    return None


def estimates(inputs, gaussian, midpoint, history, outcomes, asset, now):
    """Fit only on finalized earlier contracts and weight by prior prequential errors."""
    history = [r for r in history if r["asset"] == asset and r["model_version"] == VERSION
               and r["probability_yes"] is not None and utc(r["as_of"]) < now and available_outcome(r, outcomes, now) is not None]
    methods = {name: probability for name, probability in (("gaussian", gaussian), ("market_midpoint", midpoint))
               if probability is not None}
    fields = [(key, (key,)) for key in SIGNALS] + [
        ("logistic", tuple(key for key in SIGNALS if key != "book_imbalance")),
        ("market_informed_logistic", SIGNALS)]
    for model, names in fields:
        vector = [inputs.get(key) for key in names]
        if None in vector:
            continue
        data = [([r["signals"].get(key) for key in names], available_outcome(r, outcomes, now))
                for r in history]
        data = [(x, y) for x, y in data if None not in x]
        if len(data) < MIN_TRAIN or len({y for _, y in data}) < 2:
            continue
        x, y = zip(*data)
        estimator = make_pipeline(StandardScaler(), LogisticRegression(C=.1, max_iter=300))
        estimator.fit(x, y)
        methods[model] = float(estimator.predict_proba([vector])[0, 1])

    scores = {}
    # Score every composite member on the same previously issued contracts.
    # Exclude market-informed methods from the independent ensemble.
    members = [name for name in ("gaussian", "logistic", "momentum", "trend", "volatility",
                                 "mean_reversion", "strike_distance", "time_remaining") if name in methods]
    paired = [r for r in history if members and all(name in r["methods"] for name in members)]
    if gaussian is not None and len(members) > 1 and len(paired) >= MIN_SCORES:
        for name in members:
            errors = [(r["methods"][name] - available_outcome(r, outcomes, now)) ** 2 for r in paired]
            scores[name] = sum(errors) / len(errors)
        # A fixed, regularized inverse-loss rule, applied to point-in-time residuals.
        weights = {name: 1 / (.10 + loss) for name, loss in scores.items()}
        methods["independent_ensemble"] = sum(methods[name] * weight for name, weight in weights.items()) / sum(weights.values())
    return methods, {"paired_settled": len(paired), "brier": scores}


def fee(price):
    """Conservative generic simulated taker fee, rounded up for one contract."""
    return (Decimal("0.07") * price * (1 - price)).quantize(Decimal(".01"), rounding=ROUND_CEILING)


def paper_fill(row, outcomes, trades, quote):
    """One virtual contract at the observed ask if displayed size covers it."""
    side = row["call"]
    if side not in ("YES", "NO"):
        return None
    ask = quote.get(side.lower() + "_ask")
    # REST yes ask size is explicit. The complementary NO ask can use only an
    # observed YES bid of the same book and its own observed size.
    size = quote.get("yes_ask_size") if side == "YES" else quote.get("yes_bid_size")
    if side == "NO" and (ask is None or quote.get("yes_bid") is None
                         or not math.isclose(ask + quote["yes_bid"], 1, abs_tol=1e-9)):
        return None
    if size is None or size < 1 or ask is None or not 0 < ask < 1:
        return None
    price = Decimal(str(ask))
    charge = price + fee(price)
    if row["edge_after_fees"] is None or row["edge_after_fees"] <= 0:
        return None
    cash = paper_balance(trades, outcomes)["cash"]
    if cash < charge:
        return None
    return {"id": row["id"], "ticker": row["ticker"], "side": side, "cost": str(charge),
            "fee": str(fee(price)), "price": str(price), "issued_at": row["as_of"],
            "model_version": row["model_version"]}


def paper_balance(trades, outcomes):
    cash = Decimal("100")
    events = []
    realized = Decimal("0")
    open_cost = Decimal("0")
    wins = settled = 0
    for trade in trades:
        cost = Decimal(trade["cost"])
        cash -= cost
        events.append((utc(trade["issued_at"]), 1, -cost, cost))
        outcome = outcomes.get(trade["ticker"])
        if outcome:
            won = outcome["result"].upper() == trade["side"]
            payout = Decimal(int(won))
            realized += payout - cost
            cash += payout
            events.append((utc(outcome["settled_at"]), 0, payout, -cost))
            wins += won
            settled += 1
        else:
            open_cost += cost
    equity, peak, drawdown, curve = Decimal("100"), Decimal("100"), Decimal("0"), []
    for at, _, cash_change, cost_change in sorted(events):
        equity += cash_change + cost_change
        peak = max(peak, equity)
        drawdown = max(drawdown, (peak - equity) / peak)
        if cost_change < 0:
            curve.append({"settled_at": at, "realized_pnl": float(equity - 100)})
    return {"cash": cash, "realized": realized, "open_cost": open_cost,
            "roi_realized": float(realized / 100), "drawdown_at_cost": float(drawdown), "curve": curve[-100:],
            "win_rate": wins / settled if settled else None, "settled": settled}


def performance(predictions, outcomes):
    scored = defaultdict(list)
    for row in predictions:
        outcome = outcomes.get(row["ticker"])
        if not outcome:
            continue
        y = outcome["result"] == "yes"
        for name, p in row["methods"].items():
            q = min(1 - 1e-12, max(1e-12, p))
            scored[(row["asset"], name)].append(((p - y) ** 2, -math.log(q if y else 1 - q), (p >= .5) == y))
    return [{"asset": asset, "method": name, "n": len(items), "brier": float(np.mean([x[0] for x in items])),
             "log_loss": float(np.mean([x[1] for x in items])), "accuracy": float(np.mean([x[2] for x in items]))}
            for (asset, name), items in sorted(scored.items())]


def write_summary(root, summary):
    temp = root / "summary.tmp"
    temp.write_text(json.dumps(summary, default=str, allow_nan=False) + "\n", encoding="utf-8")
    temp.replace(root / "summary.json")


def collect(root, publish=False, stream=None, discover=kalshi_markets, get_settlement=settlement, clock=utc_now, get_book=None):
    root.mkdir(parents=True, exist_ok=True)
    predictions = Journal(root / "predictions.jsonl")
    settlements = Journal(root / "settlements.jsonl")
    trades = Journal(root / "simulated-trades.jsonl")
    failures = Journal(root / "failures.jsonl")
    started = clock()
    prior = predictions.values() if publish else []
    outcomes = {row["ticker"]: row for row in settlements.values()} if publish else {}
    held = trades.values() if publish else []
    known = {row["id"] for row in prior}
    active, issued, abstained, errors = [], 0, 0, []
    pending = sorted((row for row in prior if row["ticker"] not in outcomes and utc(row["close"]) <= started),
                     key=lambda row: row["close"], reverse=True)
    checked = set()
    cooldown = False
    for row in pending:
        if row["ticker"] in checked:
            continue
        if len(checked) >= 12 or utc(row["close"]) < started - timedelta(days=7):
            break
        checked.add(row["ticker"])
        try:
            official = verified_settlement(row, get_settlement(row["ticker"]), clock())
        except (HTTPError, URLError, TimeoutError, ValueError) as exc:
            errors.append(f"settlement:{getattr(exc, 'code', type(exc).__name__)}")
            if getattr(exc, "code", None) == 429:
                cooldown = True
                break
            continue
        if official:
            sanitized = {key: official[key] for key in ("ticker", "result", "settled_at", "close", "source")}
            settlements.put(row["ticker"], sanitized)
            outcomes[row["ticker"]] = sanitized
    last_scan = None
    for asset in (() if cooldown else SERIES):
        rows, error = discover(asset)
        if error:
            errors.append(f"{asset}:{error}")
            if "HTTP 429" in error:
                break
            continue
        last_scan = clock()
        for market in rows:
            terms = official_terms(asset, market)
            now = clock()
            if terms is None or not terms.opened <= now < terms.closes - timedelta(seconds=10):
                continue
            active.append(asset)
            forecast_key = terms.ticker + ":scheduled"
            if forecast_key in known:
                continue
            candidate_quote = stream.view(asset, now.timestamp()) if stream else {}
            quote, quote_source = quote_at(market, candidate_quote, terms, now)
            if get_book and not quote.get("research_book"):
                try:
                    snapshot = get_book(terms.ticker)
                    now = clock()
                    if not terms.opened <= now < terms.closes - timedelta(seconds=10):
                        continue
                    if snapshot:
                        quote, quote_source = snapshot, "Kalshi REST order-book snapshot"
                    else:
                        quote, quote_source = quote_at(market, candidate_quote, terms, now)
                except (HTTPError, URLError, TimeoutError, KeyError, ValueError, TypeError) as exc:
                    errors.append(f"book:{getattr(exc, 'code', type(exc).__name__)}")
                    if getattr(exc, "code", None) == 429:
                        cooldown = True
                        break
                    now = clock()
                    if not terms.opened <= now < terms.closes - timedelta(seconds=10):
                        continue
                    quote, quote_source = quote_at(market, candidate_quote, terms, now)
            ticks = stream.reference_ticks(terms.index, now) if stream else []
            bid, ask = quote.get("yes_bid"), quote.get("yes_ask")
            midpoint = (bid + ask) / 2 if bid is not None and ask is not None and 0 <= bid <= ask <= 1 else None
            reference = live_forecast(terms, ticks, now)
            signals = features_for(terms, ticks, quote, reference, now)
            gaussian = reference.get("probability_yes")
            models, calibration = estimates(signals, gaussian, midpoint, prior, outcomes, asset, now)
            p = models.get("independent_ensemble", gaussian)
            key = forecast_key if p is not None else terms.ticker + ":abstention"
            call = settlement_call(p)
            if call not in ("YES", "NO"):
                call = "ABSTAIN"
                abstained += 1
            side_ask = quote.get("yes_ask" if call == "YES" else "no_ask") if call != "ABSTAIN" else None
            edge = None
            if side_ask is not None and 0 < side_ask < 1:
                edge = (p if call == "YES" else 1 - p) - side_ask - float(fee(Decimal(str(side_ask))))
            row = {**terms.as_record(), "id": key, "as_of": now, "call": call,
                   "probability_yes": p, "probability_no": 1 - p if p is not None else None,
                   "market_midpoint": midpoint, "edge_after_fees": edge, "signals": signals,
                   "supporting_methods": [name for name, value in models.items()
                                          if call != "ABSTAIN" and settlement_call(value) == call],
                   "opposing_methods": [name for name, value in models.items()
                                        if call != "ABSTAIN" and settlement_call(value) in {"YES", "NO"} - {call}],
                   "methods": models, "calibration": calibration, "model_version": VERSION,
                   "quote_source": quote_source, "reference_status": reference["status"],
                   "reason": reference.get("reason")}
            if key in known or clock() >= terms.closes:
                continue
            if publish and predictions.put(key, row):
                known.add(key)
                prior.append(row)
                issued += 1
                fill = paper_fill(row, outcomes, held, quote)
                if fill and trades.put(key, fill):
                    held.append(fill)
        if cooldown:
            break
    for i, error in enumerate(errors):
        failures.put(f"{started.isoformat()}:{i}", {"at": started, "reason": error})
    balance = paper_balance(held, outcomes)
    def display(row):
        fields = ("asset", "ticker", "as_of", "close", "call", "probability_yes", "model_version")
        return {**{key: row[key] for key in fields},
                "official_result": outcomes.get(row["ticker"], {}).get("result")}

    summary = {"as_of": clock(), "started": started, "last_successful_scan": last_scan, "active_assets": sorted(set(active)),
               "health": "degraded" if errors else "completed", "errors": errors, "publication_enabled": publish,
               "written": issued, "abstentions_this_run": abstained, "total_records": len(prior),
               "settled_contracts": len(outcomes), "performance": performance(prior, outcomes), "paper": balance,
               "latest": [display(r) for asset in SERIES
                          for r in [next((x for x in reversed(prior) if x["asset"] == asset), None)] if r],
               "history": [display(r) for asset in SERIES for r in [x for x in prior if x["asset"] == asset][-30:]]}
    write_summary(root, summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--publish-authorized", action="store_true")
    args = parser.parse_args()
    stream = None
    key, pem = os.environ.get("ATLAS_KALSHI_KEY_ID"), os.environ.get("ATLAS_KALSHI_PRIVATE_KEY")
    if os.environ.get("ATLAS_CFBENCHMARKS_AUTHORIZED") == "true" and key and pem:
        stream = KalshiStream(key, pem.replace("\\n", "\n"), reference=True, research=True).start()
        time.sleep(45)
    try:
        result = collect(args.root, args.publish_authorized, stream, get_book=read_book)
        print(json.dumps({k: result[k] for k in ("health", "written", "settled_contracts", "active_assets")}))
    finally:
        if stream:
            stream.stop.set()


if __name__ == "__main__":
    main()
