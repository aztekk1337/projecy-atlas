"""Official Kalshi terms, CF Benchmarks ticks and finalized settlements."""

from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
import json
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from cryptography.hazmat.primitives import serialization

from live_data import SERIES, timestamp
from market_streams import KALSHI_WS, MarketSocket, RecoverStream, decimal, kalshi_headers

INDICES = {"BTC": "BRTI", "ETH": "ETHUSD_RTI", "SOL": "SOLUSD_RTI", "XRP": "XRPUSD_RTI"}
RULE_IDS = {"BTC": ("BRTI",), "ETH": ("ETHUSDRTI",), "SOL": ("SOLUSDRTI",), "XRP": ("XRPUSDRTI",)}
MARKETS = "https://external-api.kalshi.com/trade-api/v2/markets/"


@dataclass(frozen=True)
class Terms:
    asset: str
    ticker: str
    opened: object
    closes: object
    target: Decimal
    index: str
    precision: int

    def as_record(self):
        return {"asset": self.asset, "ticker": self.ticker, "open": self.opened.isoformat(),
                "close": self.closes.isoformat(), "target": format(self.target.normalize(), "f"), "index": self.index,
                "precision": self.precision}


def official_terms(asset, market):
    if not market or asset not in SERIES:
        return None
    opened = timestamp(market.get("open"))
    closes = timestamp(market.get("close"))
    ticker = market.get("ticker", "")
    target = decimal(market.get("floor_strike"))
    rules = market.get("rules", "").upper().replace("_", "")
    secondary = market.get("secondary_rules", "").lower()
    precision = next((digits for digits in (2, 4) if f"nearest {digits} decimal places" in secondary), None)
    if (not isinstance(ticker, str) or not ticker.startswith(SERIES[asset] + "-")
            or not opened or not closes or closes - opened != timedelta(minutes=15)
            or opened.minute % 15 or opened.second or opened.microsecond
            or target is None or target <= 0 or market.get("strike_type") != "greater_or_equal"
            or "CF BENCHMARKS" not in rules or rules.count("SIMPLE AVERAGE OF THE SIXTY SECONDS") != 2
            or "AT LEAST" not in rules or precision is None
            or not any(rules.count(identifier) >= 2 for identifier in RULE_IDS[asset])):
        return None
    return Terms(asset, ticker, opened, closes, target, INDICES[asset], precision)


def settlement(ticker, fetch=urlopen):
    if (not isinstance(ticker, str) or not ticker.isascii() or not ticker.replace("-", "").isalnum()
            or not ticker.startswith(tuple(f"{prefix}-" for prefix in SERIES.values()))):
        raise ValueError("Invalid Kalshi market ticker")
    headers = {"Accept": "application/json", "User-Agent": "ATLAS Oracle V2"}
    try:
        response = fetch(Request(MARKETS + ticker, headers=headers), timeout=6)
    except HTTPError as error:
        if error.code != 404:
            raise
        historical = MARKETS.replace("/v2/markets/", "/v2/historical/markets/")
        response = fetch(Request(historical + ticker, headers=headers), timeout=6)
    with response:
        row = json.loads(response.read(1_000_000)).get("market", {})
    result = row.get("result")
    settled = timestamp(row.get("settlement_ts"))
    closes = timestamp(row.get("close_time"))
    value = decimal(row.get("expiration_value"))
    payout = decimal(row.get("settlement_value_dollars"))
    if (row.get("ticker") != ticker or row.get("status") not in ("finalized", "settled")
            or result not in ("yes", "no") or not settled or not closes or settled < closes
            or value is None or value <= 0 or payout != (1 if result == "yes" else 0)):
        return None
    return {"ticker": ticker, "result": result, "settled_at": settled, "close": closes.isoformat(),
            "settlement_index": str(value), "target": str(row.get("floor_strike")),
            "strike_type": row.get("strike_type"), "open": row.get("open_time"),
            "rules": row.get("rules_primary", ""), "secondary_rules": row.get("rules_secondary", ""),
            "source": "Kalshi finalized market REST"}


class BenchmarkStream(MarketSocket):
    """An entitlement failure on the CF channel leaves market quotes running."""

    def __init__(self, key_id, pem, **kwargs):
        key = serialization.load_pem_private_key(pem.replace("\\n", "\n").encode(), password=None)
        kalshi_headers(key_id, key)
        super().__init__(KALSHI_WS, headers=lambda: kalshi_headers(key_id, key), **kwargs)
        self.reset()

    def reset(self):
        self.values = defaultdict(lambda: deque(maxlen=180))
        self.sequence = None

    def session(self, socket):
        socket.send(json.dumps({"id": 1, "cmd": "subscribe", "params": {
            "channels": ["cfbenchmarks_value"], "index_ids": list(INDICES.values())
        }}))
        while not self.stop.is_set():
            message = self.receive(socket)
            if message and message.get("type") == "cfbenchmarks_value":
                self.apply(message, time.time())

    def apply(self, message, received):
        msg = message.get("msg")
        if not isinstance(msg, dict) or msg.get("index_id") not in INDICES.values():
            return
        seq = message.get("seq")
        if not isinstance(seq, int):
            raise RecoverStream("CF Benchmarks message missing sequence")
        with self.lock:
            if self.sequence is not None and seq != self.sequence + 1:
                raise RecoverStream("CF Benchmarks sequence gap")
            self.sequence = seq
            try:
                raw = json.loads(msg.get("data", "{}"))
            except (ValueError, TypeError):
                return
            if not isinstance(raw, dict):
                return
            value = decimal(raw.get("value"))
            source = raw.get("time")
            if (raw.get("type") != "value" or raw.get("id") != msg["index_id"]
                    or not isinstance(source, int) or value is None or value <= 0
                    or not 0 <= received - source / 1000 <= 30):
                return
            ticks = self.values[msg["index_id"]]
            if not ticks or source > ticks[-1]["source_ms"]:
                ticks.append({"price": float(value), "source_ms": source, "received": received,
                              "window": msg.get("last_60s_windowed_average_15min")})

    def view(self, index, now):
        with self.lock:
            ticks = list(self.values[index])
            if not self.connected or not ticks or not 0 <= now.timestamp() - ticks[-1]["source_ms"] / 1000 <= 3:
                return []
            return ticks
