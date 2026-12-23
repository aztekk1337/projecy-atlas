"""Collector-owned shadow observations. No production forecasts or orders."""

from oracle_sql_archive import journal

from oracle_contract_model import CHECKPOINTS
from oracle_adaptive_path import path_diagnostics
from oracle_apex import collect as apex_evidence
from oracle_factors import factor_snapshot
from oracle_leviathan import checkpoint_snapshot
from oracle_multi_signal import capture
from oracle_prime import attach_prime
from oracle_quant_adapter import LIVE_VERSION, live_forecast

RESEARCH_CHECKPOINTS = (*CHECKPOINTS[:3], 3, 1, .5)

def research_checkpoint(seconds):
    return next((horizon for horizon in RESEARCH_CHECKPOINTS if 0 <= horizon * 60 - seconds < 15), None)


def research_row(terms, now, estimate, quote=None):
    level = research_checkpoint((terms.closes - now).total_seconds())
    if level not in RESEARCH_CHECKPOINTS:
        return None
    quote = quote or {}
    market = quote.get("research_book")
    observed = quote.get("event") or {}
    bid, ask = quote.get("yes_bid"), quote.get("yes_ask")
    at = now.timestamp()
    matching = (quote.get("contract") or {}).get("ticker") == terms.ticker
    fresh = (quote.get("status") == "Live" and matching
             and observed.get("source") is not None and observed.get("received") is not None
             and at - 3 <= observed["source"] <= observed["received"] <= at
             and bid is not None and ask is not None and 0 <= bid <= ask <= 1)
    midpoint = ((bid + ask) / 2 if fresh else
                market["mid"] if matching and market and at - 3 <= market["source"] <= market["received"] <= at
                else None)
    return {**terms.as_record(), **estimate, "id": f"{terms.ticker}:{level}m:{LIVE_VERSION}",
            "checkpoint": level, "as_of": now, "model_version": LIVE_VERSION,
            "source": "Authorized CF Benchmarks", "market_midpoint": midpoint,
            "market_yes_bid": bid if fresh else None, "market_yes_ask": ask if fresh else None,
            "market_no_bid": quote.get("no_bid") if fresh else None,
            "market_no_ask": quote.get("no_ask") if fresh else None}



class QuantArchive:
    def __init__(self, root):
        self.forecasts = journal(root, "quant-shadow-forecasts.jsonl")
        self.coverage = journal(root, "quant-shadow-coverage.jsonl")
        self.quotes = journal(root, "quant-book-samples.jsonl")

    def record(self, terms, ticks, quote, now, champion=None):
        if research_checkpoint((terms.closes - now).total_seconds()) is None:
            return
        estimate = live_forecast(terms, ticks, now)
        estimate["factors"] = factor_snapshot(terms, ticks, quote, estimate, now)
        attach_prime(terms, ticks, quote, estimate, now)
        if quote.get("microflow"):
            estimate["microflow"] = quote["microflow"]
        if quote.get("leviathan"):
            estimate["leviathan"] = quote["leviathan"]
        if quote.get("spot"):
            estimate["spot"] = quote["spot"]
        from math import log
        from oracle_bocpd import BOCPD
        detector = BOCPD()
        prices = [float(tick["price"]) for tick in ticks
                  if tick.get("price") and tick["source_ms"] / 1000 <= now.timestamp()
                  and tick.get("received", 0) <= now.timestamp()]
        for left, right in zip(prices, prices[1:]):
            if left > 0 and right > 0:
                detector.update(log(right / left))
        estimate["bocpd"] = detector.snapshot()
        self.record_estimate(terms, quote, now, estimate, champion)

    def record_estimate(self, terms, quote, now, estimate, champion=None):
        row = research_row(terms, now, estimate, quote)
        if row is None:
            return
        if estimate["status"] != "research_only_unvalidated":
            self.coverage.put(row["id"], row)
            return
        try:
            diagnostics = path_diagnostics(terms, estimate)
        except (ArithmeticError, KeyError, TypeError, ValueError):
            diagnostics = None
        try:
            apex = apex_evidence(terms, estimate, quote, now)
            attribution = {"version": apex["version"], "contributors": apex["contributors"],
                           "decision": apex["decision"],
                           "observed_layers": [name for name, item in apex["layers"].items()
                                               if item["quality"] != "Unavailable"]}
        except (ArithmeticError, KeyError, TypeError, ValueError):
            attribution = None
        self.forecasts.put(row["id"], {**row, "champion_probability": champion,
                                      "adaptive_path": diagnostics, "apex_attribution": attribution,
                                      "leviathan": checkpoint_snapshot(quote, now.timestamp(), terms.ticker),
                                      "multi_signal": capture(terms, quote, estimate, now)})

    def record_quote(self, terms, quote, ticks, now, champion, estimate_at):
        book = quote.get("research_book")
        as_of = int(now.timestamp())
        if not book or not 0 < terms.closes.timestamp() - as_of <= 90:
            return
        if not as_of - 2 <= book["source"] <= book["received"] <= as_of:
            return
        extras = ("observed_ofi_5s", "trade_intensity_5s", "signed_trade_volume_5s", "largest_observed_trade_5s")
        if book.get("flow_as_of", float("inf")) > as_of:
            book = {**book, **dict.fromkeys(extras)}
        # Keep receipt-time discipline even if the service woke slightly after the grid point.
        tick = next((item for item in reversed(ticks)
                     if item["source_ms"] / 1000 <= item["received"] <= as_of), None)
        if tick is not None and as_of - tick["source_ms"] / 1000 > 2:
            tick = None
        self.quotes.put(f"{terms.ticker}:{as_of}", {**terms.as_record(), **book, "as_of": as_of,
                                                   "champion_probability": champion, "estimate_at": estimate_at,
                                                   "close_epoch": terms.closes.timestamp(),
                                                   "reference_source_ms": tick["source_ms"] if tick else None})


def paired_quotes(rows, asset, horizon):
    """Select the first admissible pair per contract, using an exact same-ticker grid."""
    selected = sorted((row for row in rows if row["asset"] == asset), key=lambda row: row["as_of"])
    lookup = {(row["ticker"], row["as_of"]): row for row in selected}
    seen = set()
    for row in selected:
        ticker, at = row["ticker"], row["as_of"]
        end = lookup.get((ticker, at + horizon))
        p = row["champion_probability"]
        if ticker in seen or end is None or p is None:
            continue
        # The champion is usable only if it was generated by the sample instant.
        if row["estimate_at"] is None or row["estimate_at"] > at:
            continue
        yield {"asset": asset, "ticker": ticker, "as_of": at, "received": at,
               "close": row["close_epoch"], "future_as_of": end["as_of"], "future_received": end["as_of"],
               "yes_bid": row["yes_bid"], "no_bid": row["no_bid"],
               "future_yes_bid": end["yes_bid"], "future_no_bid": end["no_bid"],
               "shadow_probability": p, "imbalance": row["imbalance"]}
        seen.add(ticker)
