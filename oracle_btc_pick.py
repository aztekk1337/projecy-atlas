"""Immutable BTC picks and independently sourced 15-minute price history."""

from oracle_sql_archive import journal
from datetime import timedelta

from oracle_feed import MINUTE
from oracle_jsonl import utc, utc_now
from oracle_quant_adapter import LIVE_VERSION, live_forecast, settlement_call

LOCK = timedelta(minutes=5)
WINDOW = timedelta(seconds=15)
INTERVAL = timedelta(minutes=15)


def in_lock_window(close, now):
    lock = close - LOCK
    return lock <= now < lock + WINDOW


class BtcPicks:
    def __init__(self, root, clock=utc_now):
        self.contracts = journal(root, "btc-pick-contracts.jsonl")
        self.picks = journal(root, "btc-locked-picks.jsonl")
        self.clock = clock

    def observe(self, terms, ticks, now):
        close = terms.closes
        if terms.asset != "BTC" or not terms.opened <= now < close:
            return
        ticker = terms.ticker
        if ticker not in self.contracts.entries:
            self.contracts.put(ticker, terms.as_record())
        lock = close - LOCK
        if not in_lock_window(close, now) or ticker in self.picks.entries:
            return
        estimate = live_forecast(terms, ticks, now, simulate=False)
        if estimate.get("probability_yes") is None and now < lock + WINDOW - timedelta(seconds=2):
            return  # Give the reference feed time to recover before abstaining.
        with self.picks.open() as stream:
            recorded = self.clock()
            if ticker in self.picks.entries or not lock <= now <= recorded < lock + WINDOW:
                return
            p = estimate.get("probability_yes")
            direction = settlement_call(p)
            pick = direction if direction in ("YES", "NO") else "ABSTAIN"
            self.picks.append(stream, ticker, {
                **terms.as_record(), "id": f"{ticker}:locked-5m", "as_of": now,
                "recorded_at": recorded, "model_version": LIVE_VERSION,
                "pick": pick, "probability_yes": p,
                "reason": estimate.get("reason") or ("Near 50%" if pick == "ABSTAIN" else None),
            })

    def history(self, outcomes, now, limit=192):
        picks = {row["ticker"]: row for row in self.picks.values()}
        contracts = sorted(self.contracts.values(), key=lambda row: utc(row["close"]))[-limit:]
        return [
            history_row(terms, picks.get(terms["ticker"]), outcomes.get(terms["ticker"]), now)
            for terms in contracts
        ]


def history_row(terms, pick, result, now):
    close = utc(terms["close"])
    final = None
    if (result and result.get("source") == "Kalshi finalized market REST"
            and utc(result["close"]) == close <= utc(result["settled_at"]) <= now
            and result["result"] in ("yes", "no")):
        final = result["result"].upper()
    call = pick["pick"] if pick else ("Waiting" if now < close - LOCK + WINDOW else "Missed lock")
    correct = (call == final) if final and call in ("YES", "NO") else None
    return {**terms, "pick": call, "kalshi_result": final, "correct": correct,
            **{key: pick.get(key) if pick else None for key in
               ("id", "as_of", "recorded_at", "model_version", "probability_yes", "reason")}}


def spot_history(candles, now):
    """Use the first open and last close of complete Coinbase quarter-hours."""
    history = {}
    if candles.empty:
        return history
    for opened, minutes in candles.groupby(candles.index.floor("15min")):
        close = opened + INTERVAL
        if close > now or len(minutes) != 15 or any(
            timestamp != opened + offset * MINUTE for offset, timestamp in enumerate(minutes.index)
        ):
            continue
        first, last = float(minutes.iloc[0]["Open"]), float(minutes.iloc[-1]["Close"])
        history[close] = ("UP" if last > first else "DOWN" if last < first else "FLAT")
    return history
