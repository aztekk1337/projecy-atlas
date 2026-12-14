"""Independent one-contract late-window shadow strategy; never places orders."""
from datetime import timedelta
from math import isfinite
from oracle_confirmed_calls import evaluate_evidence, fee_estimate
from oracle_jsonl import utc, utc_now
from oracle_quant_adapter import live_forecast
from oracle_sql_archive import journal

VERSION = "late-scalp-v1"
MIN_EDGE = .01
HOLD = 5
MIN_LEFT = 75
MAX_LEFT = 300
PROFIT = .20
LOSS = .20
TRAIL_START = .15
TRAIL_GAP = .10
EXIT_LEFT = 30


def fresh_bid(terms, quote, side, now):
    event = quote.get("event") or {}
    at = now.timestamp()
    source, received = event.get("source"), event.get("received")
    bid = quote.get(side.lower() + "_bid")
    if (quote.get("status") != "Live" or (quote.get("contract") or {}).get("ticker") != terms.ticker
            or source is None or received is None or not at - 3 <= source <= received <= at
            or bid is None or not isfinite(bid) or not 0 < bid < 1):
        return None
    return bid


def exit_reason(roi, peak, seconds, reversal):
    if roi >= PROFIT - 1e-9:
        return "take profit"
    if roi <= -LOSS + 1e-9:
        return "stop loss"
    if peak >= TRAIL_START and peak - roi >= TRAIL_GAP:
        return "trailing profit protection"
    if reversal:
        return "sustained reversal"
    if seconds <= EXIT_LEFT:
        return "pre-close exit"
    return None


class ScalpResearch:
    def __init__(self, root, clock=utc_now):
        self.entries = journal(root, "btc-scalp-entries.jsonl")
        self.exits = journal(root, "btc-scalp-exits.jsonl")
        self.clock = clock
        self.ticker = None
        self.streak = None
        self.reverse = None
        self.peak = float("-inf")

    @staticmethod
    def advance(streak, side, stamp):
        if streak is None or streak[0] != side or stamp < streak[2] or stamp - streak[2] > 3:
            return (side, stamp, stamp, 1)
        if stamp == streak[2]:
            return streak
        return (side, streak[1], stamp, streak[3] + 1)

    def observe(self, terms, ticks, quote, now):
        if terms is None or terms.asset != "BTC" or not terms.opened <= now < terms.closes:
            self.streak = self.reverse = None
            return
        key = terms.ticker
        if self.ticker != key:
            # Reload persisted positions once on contract change/restart.
            self.entries.values()
            self.exits.values()
            self.ticker = key
            self.streak = self.reverse = None
            self.peak = float("-inf")
        if key in self.exits.entries:
            return
        seconds = (terms.closes - now).total_seconds()
        entry = self.entries.entries.get(key)
        if entry is None:
            if not MIN_LEFT <= seconds < MAX_LEFT:
                self.streak = None
                return
            signal, _ = evaluate_evidence(terms, live_forecast(terms, ticks, now), quote, now, min_edge=MIN_EDGE)
            if signal is None:
                self.streak = None
                return
            stamp = signal["source_ms"] / 1000
            self.streak = self.advance(self.streak, signal["pick"], stamp)
            if self.streak[2] - self.streak[1] < HOLD or self.streak[3] < 3:
                return
            with self.entries.open() as db:
                recorded = self.clock()
                if (key in self.entries.entries or not now <= recorded < terms.closes - timedelta(seconds=MIN_LEFT)
                        or (recorded - now).total_seconds() > 2 or recorded.timestamp() - stamp > 3
                        or recorded.timestamp() - quote["event"]["source"] > 3):
                    return
                self.entries.append(db, key, {**terms.as_record(), **signal, "recorded_at": recorded,
                                               "model_version": VERSION, "qty": 1})
            self.streak = None
            return
        side = entry["pick"]
        bid = fresh_bid(terms, quote, side, now)
        if bid is None:
            self.reverse = None
            return
        cost = entry["entry_ask"] + entry["fee_estimate"]
        roi = (bid - fee_estimate(bid) - cost) / cost
        self.peak = max(self.peak, roi)
        forecast = live_forecast(terms, ticks, now, simulate=False)
        p, stamp = forecast.get("probability_yes"), forecast.get("source_ms")
        against = p is not None and isfinite(p) and 0 <= p <= 1 and (p if side == "YES" else 1-p) <= .40
        if against and stamp is not None and now.timestamp()-3 <= stamp/1000 <= now.timestamp():
            self.reverse = self.advance(self.reverse, side, stamp/1000)
        else:
            self.reverse = None
        reversal = self.reverse and self.reverse[2] - self.reverse[1] >= HOLD and self.reverse[3] >= 3
        reason = exit_reason(roi, self.peak, seconds, reversal)
        if not reason:
            return
        with self.exits.open() as db:
            recorded = self.clock()
            if (key in self.exits.entries or not now <= recorded < terms.closes
                    or (recorded - now).total_seconds() > 2 or recorded.timestamp()-quote["event"]["source"] > 3):
                return
            self.exits.append(db, key, {**terms.as_record(), "recorded_at": recorded, "exit_bid": bid,
                "exit_fee": fee_estimate(bid), "reason": reason, "model_version": VERSION})


def score_scalps(entries, exits, outcomes, now):
    rows = []
    for entry in sorted(entries, key=lambda r: utc(r["close"]), reverse=True):
        key, side = entry["ticker"], entry["pick"]
        out = exits.get(key)
        result = outcomes.get(key)
        cost = entry["entry_ask"] + entry["fee_estimate"]
        reason, exit_price, pnl = "Pending", None, None
        if out:
            reason, exit_price = out["reason"], out["exit_bid"]
            pnl = exit_price - out["exit_fee"] - cost
        elif (result and result.get("source") == "Kalshi finalized market REST"
              and utc(result["close"]) == utc(entry["close"]) <= utc(result["settled_at"]) <= now
              and result["result"] in ("yes", "no")):
            reason, exit_price = "official settlement", int(side.lower() == result["result"])
            pnl = exit_price - cost
        rows.append({**entry, "exit_reason": reason, "exit_price": exit_price, "paper_pnl": pnl})
    return rows
