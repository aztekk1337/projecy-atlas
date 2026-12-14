"""Experimental BTC confirmation calls; immutable, paper-only, independently scored."""
from datetime import timedelta
from decimal import Decimal, ROUND_CEILING
import math

from oracle_sql_archive import journal
from oracle_jsonl import utc, utc_now
from oracle_quant_adapter import live_forecast

VERSION = "atlas-confirmed-v1"
MIN_OBSERVATION = timedelta(minutes=1)
CUTOFF = timedelta(minutes=5)
HOLD_SECONDS = 10
MIN_CONFIDENCE = .65
MIN_EDGE = .03
MAX_SPREAD = .10


def fee_estimate(ask):
    """Illustrative one-contract general taker fee, multiplier 1; not a live fee quote."""
    price = Decimal(str(ask))
    return float((Decimal("7") * price * (1 - price)).to_integral_value(rounding=ROUND_CEILING) / 100)


def evaluate_evidence(terms, estimate, quote, now, *, min_edge=MIN_EDGE):
    """Fail closed on missing/stale inputs; no forward-looking or proxy prices."""
    if quote.get("status") != "Live" or (quote.get("contract") or {}).get("ticker") != terms.ticker:
        return None, 'Quote not live or ticker mismatch'
    at = now.timestamp()
    event = quote.get("event") or {}
    source, received = event.get("source"), event.get("received")
    if source is None or received is None or not at - 3 <= source <= received <= at:
        return None, 'Quote stale or timing invalid'
    p = estimate.get("probability_yes")
    t = (estimate.get("simulation") or {}).get("probability_yes")
    stamp = estimate.get("source_ms")
    momentum = estimate.get("reference_momentum")
    if (p is None or t is None or stamp is None or momentum is None
            or not all(map(math.isfinite, (p, t, stamp, momentum)))
            or not 0 <= p <= 1 or not 0 <= t <= 1 or not at - 3 <= stamp / 1000 <= at):
        return None, 'Forecast unavailable or stale'
    if min(p, t) >= MIN_CONFIDENCE:
        if momentum <= 0:
            return None, "Momentum veto: YES"
        side, confidence = "YES", min(p, t)
    elif max(p, t) <= 1 - MIN_CONFIDENCE:
        if momentum >= 0:
            return None, "Momentum veto: NO"
        side, confidence = "NO", min(1 - p, 1 - t)
    elif (p >= .5) != (t >= .5):
        return None, "Models disagree on direction"
    else:
        return None, "Dual-model confidence below 65%"
    bid, ask = quote.get(side.lower() + "_bid"), quote.get(side.lower() + "_ask")
    if bid is None or ask is None or not 0 < bid <= ask < 1 or ask - bid > MAX_SPREAD + 1e-9:
        return None, 'Bid/ask missing, invalid or spread too wide'
    fee = fee_estimate(ask)
    edge = confidence - ask - fee
    if edge < min_edge - 1e-9:
        return None, 'Insufficient edge after fees'
    # Fresh observed trade flow can veto a call, never inflate its probability.
    book = quote.get("research_book") or {}
    flow = book.get("signed_trade_volume_5s")
    flow_at, age = book.get("flow_as_of"), book.get("trade_age")
    if (flow is not None and flow_at is not None and age is not None
            and 0 <= at - flow_at + age <= 3 and flow_at <= at and age >= 0):
        if (side == "YES" and flow < 0) or (side == "NO" and flow > 0):
            return None, 'Opposing fresh trade flow'
    else:
        flow = None
    return {"pick": side, "probability_yes": p, "student_t_yes": t,
            "confidence": confidence, "entry_ask": ask, "fee_estimate": fee,
            "edge_estimate": edge, "source_ms": stamp, "reference_momentum": momentum,
            "signed_trade_volume_5s": flow}, "Eligible"


def evidence(terms, estimate, quote, now):
    return evaluate_evidence(terms, estimate, quote, now)[0]


class ConfirmedCalls:
    def __init__(self, root, clock=utc_now):
        self.contracts = journal(root, "confirmed-btc-contracts.jsonl")
        self.calls = journal(root, "confirmed-btc-calls.jsonl")
        self.clock = clock
        self.streak = None

    def observe(self, terms, ticks, quote, now):
        if terms.asset != "BTC" or not terms.opened <= now < terms.closes:
            self.streak = None
            return "Outside active BTC contract"
        ticker = terms.ticker
        if ticker not in self.contracts.entries:
            self.contracts.put(ticker, terms.as_record())
        if ticker in self.calls.entries:
            self.streak = None
            return "Already locked"
        if not terms.opened + MIN_OBSERVATION <= now < terms.closes - CUTOFF:
            self.streak = None
            return "Outside strict entry window"
        signal, reason = evaluate_evidence(terms, live_forecast(terms, ticks, now), quote, now)
        if signal is None:
            self.streak = None
            return reason
        stamp = signal["source_ms"] / 1000
        key = ticker, signal["pick"]
        if self.streak is None or self.streak[0] != key or stamp - self.streak[2] > 3 or stamp < self.streak[2]:
            self.streak = (key, stamp, stamp, 1)
            return "Building 10s confirmation"
        _, first, last, count = self.streak
        if stamp == last:
            return "Repeated source tick"
        self.streak = (key, first, stamp, count + 1)
        if stamp - first < HOLD_SECONDS or count + 1 < 5:
            return "Building 10s confirmation"
        with self.calls.open() as stream:
            recorded = self.clock()
            if (ticker in self.calls.entries or not now <= recorded < terms.closes - CUTOFF
                    or (recorded - now).total_seconds() > 2
                    or recorded.timestamp() - stamp > 3):
                return "Lock rejected: duplicate or recording delay"
            inserted = self.calls.append(stream, ticker, {**terms.as_record(), **signal,
                "id": f"{ticker}:confirmed-v1", "as_of": now, "recorded_at": recorded,
                "model_version": VERSION, "confirmation_seconds": stamp - first})
        self.streak = None
        return "Locked" if inserted is not False else "Lock rejected: duplicate or recording delay"

    def history(self, outcomes, now, limit=192):
        calls = {row["ticker"]: row for row in self.calls.values()}
        contracts = sorted(self.contracts.values(), key=lambda row: utc(row["close"]))[-limit:]
        return score_history(contracts, calls, outcomes, now)


def score_history(contracts, calls, outcomes, now):
    rows = []
    for contract in sorted(contracts, key=lambda row: utc(row["close"])):
        ticker = contract["ticker"]
        call = calls.get(ticker)
        close = utc(contract["close"])
        final = outcomes.get(ticker)
        result = None
        if (final and final.get("source") == "Kalshi finalized market REST"
                and utc(final["close"]) == close <= utc(final["settled_at"]) <= now
                and final["result"] in ("yes", "no")):
            result = final["result"].upper()
        status = call["pick"] if call else ("WAITING" if now < close - CUTOFF else "NO TRADE")
        correct = status == result if result and call else None
        pnl = (int(correct) - call["entry_ask"] - call["fee_estimate"]) if correct is not None else None
        rows.append({**contract, **(call or {}), "pick": status, "kalshi_result": result,
                     "correct": correct, "paper_pnl": pnl})
    return rows
