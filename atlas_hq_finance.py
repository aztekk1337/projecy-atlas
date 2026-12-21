"""Read-only HTTP adapter over Atlas' existing Finance 15m market data."""
from dataclasses import asdict
from datetime import datetime, timezone
from threading import Lock
from time import monotonic
from urllib.parse import parse_qs

from live_data import nonnegative, probability, timestamp
from oracle_finance import FinanceFeed, SERIES_ID, QUARTER, quote_status, settlement_adapter, valid_contract_ticker

def now_utc():
    return datetime.now(timezone.utc)

def bounded_text(value, size):
    return value[:size] if isinstance(value, str) else ""

def series_record(row):
    return {**asdict(row), "sources": row.sources[:8]}

class FinanceRoutes:
    def __init__(self, feed=None, *, clock=monotonic, now=now_utc):
        self.feed = FinanceFeed() if feed is None else feed
        self.clock, self.now = clock, now
        self.lock, self.cache = Lock(), {}

    def cached(self, key, ttl, get):
        # Bound network work and cache requests across tabs. Do not serve stale data as current.
        if not self.lock.acquire(timeout=.25):
            return None, "Finance data is already refreshing."
        try:
            current = self.clock()
            expiry, value, error = self.cache.get(key, (0, None, ""))
            if current < expiry:
                return value, error
            value, error = get()
            self.cache[key] = (self.clock() + (3 if error else ttl), value, error)
            if len(self.cache) > 128:
                self.cache.pop(next(iter(self.cache)))
            return value, error
        finally:
            self.lock.release()

    def route(self, query):
        bad = (400, {"error": "Invalid finance request."})
        if len(query) > 300:
            return bad
        try:
            args = parse_qs(query, strict_parsing=True, keep_blank_values=True, max_num_fields=3)
        except ValueError:
            return bad
        if set(args) - {"series", "view", "contract"} or any(len(v) != 1 or not v[0] for v in args.values()):
            return bad
        ticker = args.get("series", [""])[0]
        contract = args.get("contract", [""])[0]
        view = args.get("view", ["contracts"])[0]
        if (view not in ("contracts", "results", "book") or bool(contract) != (view == "book")
                or args and not ticker or ticker and not SERIES_ID.fullmatch(ticker)):
            return bad

        rows, error = self.cached(("catalog",), 1800, self.feed.catalog)
        if error:
            return 503, {"error": error}
        if not ticker:
            return self.ok(series=[series_record(row) for row in rows[:80]])
        series = next((row for row in rows if row.ticker == ticker), None)
        if not series:
            return 404, {"error": "Finance series not found."}
        meta = series_record(series)
        if view == "results":
            rows, error = self.cached(("results", ticker), 60, lambda: self.feed.recent_results(series))
            if error:
                return 503, {"error": error}
            return self.ok(series=meta, results=[
                {"ticker": r["Contract"], "outcome": r["Outcome"], "closed": r["Closed UTC"].isoformat(),
                 "finalized": r["Finalized UTC"].isoformat(), "official_value": bounded_text(str(r["Official value"]), 120)}
                for r in rows[:12] if valid_contract_ticker(series, r["Contract"])
            ])

        if contract and not valid_contract_ticker(series, contract):
            return bad
        rows, error = self.cached(("contracts", ticker), 12, lambda: self.feed.snapshot(series))
        if error:
            return 503, {"error": error}
        now = self.now()
        active = []
        for row in rows[:20]:
            opened, closed = timestamp(row.get("open")), timestamp(row.get("close"))
            if (not opened or not closed or not opened <= now < closed or closed - opened != QUARTER
                    or not valid_contract_ticker(series, row.get("ticker"))):
                continue
            status = quote_status(row, now)
            quotes = {k: probability(row.get(k)) if status == "REST snapshot" else None
                      for k in ("yes_bid", "yes_ask", "no_bid", "no_ask", "mid")}
            active.append({
                "ticker": row["ticker"], "title": bounded_text(row.get("title"), 180),
                "open": opened.isoformat(), "close": closed.isoformat(), "observed": row.get("observed"),
                "status": status, **quotes, "floor_strike": nonnegative(row.get("floor_strike")),
                "rules": bounded_text(row.get("rules"), 1800), "secondary_rules": bounded_text(row.get("secondary_rules"), 1200),
                **settlement_adapter(series, row),
            })
        if view != "book":
            return self.ok(series=meta, contracts=active)

        chosen = next((row for row in active if row["ticker"] == contract), None)
        if not chosen:
            return 404, {"error": "No active contract matches that series and ticker."}
        def observed_book():
            book, error = self.feed.orderbook(series, contract)
            return (book, self.now().isoformat()), error

        result, error = self.cached(("book", ticker, contract), 12, observed_book)
        if error:
            return 503, {"error": error}
        # Upstream IO may have completed after the contract expired.
        if self.now() >= timestamp(chosen["close"]):
            return 404, {"error": "Contract closed while the order book was loading."}
        book, observed = result
        return self.ok(series=meta, contract=contract, observed=observed, book=book)

    def ok(self, **data):
        return 200, {"schema": 1, "mode": "read-only", "updated_at_ms": int(self.now().timestamp()*1000), **data}
