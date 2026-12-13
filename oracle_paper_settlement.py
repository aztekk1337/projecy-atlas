"""Bounded, nonblocking official result lookup for isolated browser paper portfolios."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
import re
import time

from live_data import SERIES
from oracle_contract_data import settlement, official_terms
from oracle_jsonl import utc, utc_now
from market_streams import decimal

MAX_PENDING = 16


def valid_ticker(ticker):
    if not isinstance(ticker, str) or not re.fullmatch(r"[A-Z0-9-]{1,80}", ticker):
        return None
    return next((asset for asset, prefix in SERIES.items() if ticker.startswith(prefix + "-")), None)


def official_result(ticker):
    asset = valid_ticker(ticker)
    if not asset:
        return None
    result = settlement(ticker)
    if not result:
        return None
    if result.get("result") not in ("yes", "no") or decimal(result.get("settlement_index")) is None:
        return None
    terms = official_terms(asset, {**result, "floor_strike": result["target"]})
    now = utc_now()
    if (not terms or terms.ticker != ticker or result["source"] != "Kalshi finalized market REST"
            or not terms.closes <= utc(result["settled_at"]) <= now
            or (decimal(result["settlement_index"]) >= terms.target) != (result["result"] == "yes")):
        return None
    return {**terms.as_record(), "result": result["result"], "settled_at": utc(result["settled_at"]).isoformat(),
            "source": result["source"]}


class SettlementCache:
    def __init__(self, fetch=official_result, capacity=256):
        self.fetch, self.capacity = fetch, capacity
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="atlas-paper-settle")
        self.lock = Lock()
        self.items = OrderedDict()

    def poll(self, tickers):
        if not isinstance(tickers, list):
            return {}
        keys = list(dict.fromkeys(t for t in tickers[:MAX_PENDING] if valid_ticker(t)))
        now = time.monotonic()
        results = {}
        with self.lock:
            for ticker in keys:
                item = self.items.get(ticker)
                if item is None:
                    if len(self.items) >= self.capacity:
                        removable = next((k for k,v in self.items.items() if v["future"] is None or v["future"].done()), None)
                        if removable is None:
                            continue
                        self.items.pop(removable)
                    item = {"future": None, "result": None, "next": 0}
                    self.items[ticker] = item
                self.items.move_to_end(ticker)
                future = item["future"]
                if future is not None and future.done():
                    try:
                        item["result"] = future.result()
                    except Exception:
                        item["result"] = None
                    item["future"] = None
                    item["next"] = now + 60
                if item["result"]:
                    results[ticker] = item["result"]
                elif item["future"] is None and now >= item["next"]:
                    running = sum(v["future"] is not None and not v["future"].done() for v in self.items.values())
                    if running < 2:
                        item["future"] = self.pool.submit(self.fetch, ticker)
        return results


CACHE = SettlementCache()
