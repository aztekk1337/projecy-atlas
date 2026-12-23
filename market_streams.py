"""Read-only, shared Coinbase Exchange and authenticated Kalshi market streams."""

import base64
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
import json
import math
import random
from statistics import median
from threading import Event, RLock, Thread
import time

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa
from websockets.exceptions import InvalidStatus, WebSocketException
from websockets.sync.client import connect

from live_data import SERIES, kalshi_markets, timestamp
from oracle_leviathan import TradeTape, normalize

COINBASE_WS = "wss://ws-feed.exchange.coinbase.com"
KALSHI_PATH = "/trade-api/ws/v2"
KALSHI_WS = "wss://external-api-ws.kalshi.com" + KALSHI_PATH
PRODUCTS = {f"{asset}-USD" for asset in SERIES}
KRAKEN_PRODUCTS = {f"{asset}/USD" for asset in SERIES}
MARKET_CHANNELS = ["ticker", "trade", "orderbook_delta"]


def kalshi_headers(key_id, key, millis=None):
    stamp = str(int(time.time() * 1000) if millis is None else millis)
    message = (stamp + "GET" + KALSHI_PATH).encode()
    if isinstance(key, ed25519.Ed25519PrivateKey):
        signature = key.sign(message)
    elif isinstance(key, rsa.RSAPrivateKey):
        signature = key.sign(message, padding.PSS(mgf=padding.MGF1(hashes.SHA256()),
                                                 salt_length=padding.PSS.DIGEST_LENGTH), hashes.SHA256())
    else:
        raise ValueError("Unsupported Kalshi signing key")
    return {"KALSHI-ACCESS-KEY": key_id, "KALSHI-ACCESS-TIMESTAMP": stamp,
            "KALSHI-ACCESS-SIGNATURE": base64.b64encode(signature).decode()}


def decimal(value):
    try:
        parsed = Decimal(str(value))
        return parsed if parsed.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def levels(rows, maximum=None):
    book = {}
    for row in rows:
        if not isinstance(row, list) or len(row) != 2:
            raise ValueError("Invalid price level")
        price, size = map(decimal, row)
        if price is None or size is None or price < 0 or size < 0:
            raise ValueError("Invalid price level")
        if maximum is not None and price > maximum:
            raise ValueError("Invalid quote probability")
        if size:
            book[price] = size
    return book


def source_time(message, key="ts_ms"):
    value = message.get(key)
    if isinstance(value, int) and 0 < value < 10**14:
        return value / 1000
    at = timestamp(message.get("time") or message.get("ts"))
    return at.timestamp() if at else None


def event(value, message, received):
    return {"value": value, "source": source_time(message), "received": received}


def health(connected, observation, now):
    if not connected:
        return "Disconnected"
    if observation is None:
        return "Connecting"
    age = now - observation["received"]
    source = observation["source"]
    if age > 30 or (source is not None and now - source > 30):
        return "Stale"
    if source is None or age > 5 or not -1 <= now - source <= 5:
        return "Delayed"
    return "Live"


def retry_after(value):
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        try:
            return max(1, parsedate_to_datetime(value).timestamp() - time.time())
        except (ValueError, TypeError):
            return 60


def retry_delay(error):
    if not isinstance(error, InvalidStatus):
        return 0
    if error.response.status_code == 429:
        return retry_after(error.response.headers.get("Retry-After"))
    return 60 if error.response.status_code in (401, 403) else 0


def latency_summary(samples):
    if not samples:
        return {"samples": 0, "median_ms": None, "p95_ms": None, "max_ms": None}
    ordered = sorted(samples)
    return {"samples": len(ordered), "median_ms": median(ordered),
            "p95_ms": ordered[math.ceil(.95 * len(ordered)) - 1], "max_ms": ordered[-1]}


class RecoverStream(Exception):
    """A subscription or sequence must be recovered from a fresh snapshot."""


class MarketSocket:
    def __init__(self, url, headers=lambda: {}, dial=connect):
        self.url, self.headers, self.dial = url, headers, dial
        self.lock, self.stop = RLock(), Event()
        self.connected = False
        self.error = ""
        self.connections = 0
        self.worker = None
        self.latencies = defaultdict(lambda: deque(maxlen=512))
        self.last_source = {}

    def record_latency(self, asset, message, received):
        source = source_time(message)
        if source is None or source <= self.last_source.get(asset, 0):
            return
        self.last_source[asset] = source
        if 0 <= received - source <= 30:
            self.latencies[asset].append((received - source) * 1000)

    def latency(self, asset):
        with self.lock:
            return latency_summary(self.latencies.get(asset, ()))

    def start(self):
        with self.lock:
            if self.worker is None:
                from atlas_worker import supervise_worker

                self.worker = supervise_worker("atlas-market-socket", self.run, self.stop)
        return self

    def run(self):
        backoff = 1
        while not self.stop.is_set():
            started = time.monotonic()
            minimum = 0
            try:
                with self.dial(self.url, additional_headers=self.headers(), open_timeout=8,
                               ping_interval=10, ping_timeout=10, max_size=8_000_000) as socket:
                    with self.lock:
                        self.reset()
                        self.latencies.clear()
                        self.last_source.clear()
                        self.connected = True
                        self.connections += 1
                        self.error = ""
                    self.session(socket)
            except (OSError, WebSocketException, RecoverStream, ValueError) as error:
                minimum = retry_delay(error)
                with self.lock:
                    self.error = (f"HTTP {error.response.status_code}" if isinstance(error, InvalidStatus)
                                  else str(error) if isinstance(error, RecoverStream)
                                  else type(error).__name__)
            finally:
                with self.lock:
                    self.connected = False
            if time.monotonic() - started > 30:
                backoff = 1
            self.stop.wait(max(minimum, backoff + random.uniform(0, .5)))
            backoff = min(30, backoff * 2)

    @staticmethod
    def receive(socket, *, allow_errors=False):
        try:
            message = json.loads(socket.recv(timeout=1))
        except TimeoutError:
            return None
        if not isinstance(message, dict):
            raise RecoverStream("Invalid exchange message")
        if message.get("type") == "error" and not allow_errors:
            raise RecoverStream("Exchange rejected the market subscription")
        return message


class CoinbaseStream(MarketSocket):
    def __init__(self, dial=connect, volume=False):
        self.volume = volume
        super().__init__(COINBASE_WS, dial=dial)
        self.reset()

    def reset(self):
        self.books = {}
        self.trades = {}
        self.tickers = {}
        self.last_heartbeat = time.monotonic()
        self.tapes = {}

    def session(self, socket):
        socket.send(json.dumps({"type": "subscribe", "product_ids": sorted(PRODUCTS),
                                "channels": ["ticker", "matches", "level2_batch", "heartbeat"]}))
        while not self.stop.is_set():
            message = self.receive(socket)
            if message:
                self.apply(message, time.time())
            if time.monotonic() - self.last_heartbeat > 15:
                raise RecoverStream("Coinbase heartbeat timed out")

    def apply(self, message, received):
        product, kind = message.get("product_id"), message.get("type")
        if product not in PRODUCTS:
            return
        with self.lock:
            if kind == "heartbeat":
                self.last_heartbeat = time.monotonic()
            elif kind in ("ticker", "match", "last_match"):
                price, when = decimal(message.get("price")), source_time(message)
                if price is None or price <= 0 or when is None:
                    return
                if kind == "ticker":
                    self.record_latency(product.split("-")[0], message, received)
                if self.volume and kind == "match":
                    trade = normalize("Coinbase", message, when, received)
                    if trade is not None:
                        if product not in self.tapes:
                            self.tapes[product] = TradeTape("Coinbase")
                        self.tapes[product].observe(trade)
                destination = self.tickers if kind == "ticker" else self.trades
                previous = destination.get(product)
                if previous is None or when >= previous["source"]:
                    destination[product] = event(float(price), message, received)
            elif kind == "snapshot":
                self.books[product] = (levels(message.get("bids", [])), levels(message.get("asks", [])),
                                       event(None, message, received))
            elif kind in ("l2update", "level2") and product in self.books:
                bids, asks, _ = self.books[product]
                for side, raw_price, raw_size in message.get("changes", []):
                    price, size = decimal(raw_price), decimal(raw_size)
                    if side not in ("buy", "sell") or price is None or size is None or price <= 0 or size < 0:
                        raise RecoverStream("Invalid Coinbase book update")
                    book = bids if side == "buy" else asks
                    if size:
                        book[price] = size
                    else:
                        book.pop(price, None)
                self.books[product] = (bids, asks, event(None, message, received))

    def view(self, asset, now=None):
        now = time.time() if now is None else now
        product = f"{asset}-USD"
        with self.lock:
            observations = [item for item in (self.tickers.get(product), self.trades.get(product)) if item]
            trade = max(observations, key=lambda item: item["source"], default=None)
            bids, asks, book = self.books.get(product, ({}, {}, None))
            status = health(self.connected, trade, now)
            book_status = health(self.connected, book, now)
            return {"price": trade["value"] if trade else None, "event": trade, "status": status,
                    "bid": float(max(bids)) if bids and book_status == "Live" else None,
                    "ask": float(min(asks)) if asks and book_status == "Live" else None,
                    "book_status": book_status, "error": self.error}

    def volume_view(self, asset, now):
        with self.lock:
            tape = self.tapes.get(f"{asset}-USD")
            return tape.view(now) if self.connected and tape else None

    def price_path(self, asset, now, lookback=30):
        with self.lock:
            tape = self.tapes.get(f"{asset}-USD")
            return tape.price_path(now, lookback) if self.connected and tape else []


class KrakenTradeStream(MarketSocket):
    def __init__(self, dial=connect):
        super().__init__("wss://ws.kraken.com/v2", dial=dial)
        self.reset()

    def reset(self):
        self.tapes = {}

    def session(self, socket):
        socket.send(json.dumps({"method": "subscribe", "params": {
            "channel": "trade", "symbol": [f"{asset}/USD" for asset in SERIES], "snapshot": False}}))
        seen = time.monotonic()
        while not self.stop.is_set():
            message = self.receive(socket)
            if message:
                seen = time.monotonic()
                if message.get("success") is False:
                    raise RecoverStream("Kraken rejected trade subscription")
                self.apply(message, time.time())
            if time.monotonic() - seen > 15:
                raise RecoverStream("Kraken trade socket timed out")

    def apply(self, message, received):
        rows = message.get("data")
        if message.get("channel") != "trade" or message.get("type") != "update" or not isinstance(rows, list):
            return
        with self.lock:
            for row in rows:
                if not isinstance(row, dict):
                    continue
                symbol = row.get("symbol")
                if symbol not in KRAKEN_PRODUCTS:
                    continue
                trade = normalize("Kraken", row, source_time({"time": row.get("timestamp")}), received)
                if trade is not None:
                    if symbol not in self.tapes:
                        self.tapes[symbol] = TradeTape("Kraken")
                    self.tapes[symbol].observe(trade)

    def volume_view(self, asset, now):
        with self.lock:
            tape = self.tapes.get(f"{asset}/USD")
            return tape.view(now) if self.connected and tape else None

    def price_path(self, asset, now, lookback=30):
        with self.lock:
            tape = self.tapes.get(f"{asset}/USD")
            return tape.price_path(now, lookback) if self.connected and tape else []


class KalshiStream(MarketSocket):
    def __init__(self, key_id, pem, dial=connect, discover=None, research=False, reference=False, fast_reference=False, volume=False):
        key = serialization.load_pem_private_key(pem.encode(), password=None)
        kalshi_headers(key_id, key)  # Validate algorithm before starting a thread.
        super().__init__(KALSHI_WS, headers=lambda: kalshi_headers(key_id, key), dial=dial)
        self.research = research
        self.volume = volume
        from oracle_contract_data import INDICES
        from oracle_reference import ReferenceSubscriptions

        self.reference = ReferenceSubscriptions(INDICES.values(), fast_reference) if reference else None
        from atlas_feed_watchdog import ReferenceWatchdog
        self.reference_watchdog = ReferenceWatchdog()
        self.discover = discover or (lambda asset: kalshi_markets(asset, self.throttled))
        self.discovery_retry_at = 0
        self.contracts, self.discovery_error = {}, {}
        self.inactive = {}
        self.wakeup = Event()
        self.discovery_worker = None
        self.reset()

    def start(self):
        with self.lock:
            if self.discovery_worker is None:
                from atlas_worker import supervise_worker

                self.discovery_worker = supervise_worker("atlas-market-discovery", self.discover_contracts, self.stop)
        return super().start()

    def reset(self):
        self.books, self.sequences, self.tickers, self.trades = {}, {}, {}, {}
        self.book_flow, self.trade_flow = {}, {}
        self.tapes = {}
        self.depth_history = {}

    def throttled(self, retry):
        with self.lock:
            self.discovery_retry_at = max(self.discovery_retry_at, time.monotonic() + retry_after(retry))

    @staticmethod
    def is_open(row, now):
        if not row:
            return False
        opened, closes = timestamp(row.get("open")), timestamp(row.get("close"))
        return bool(opened and closes and opened.timestamp() <= now < closes.timestamp())

    def discover_contracts(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            while not self.stop.is_set():
                with self.lock:
                    delay = self.discovery_retry_at - time.monotonic()
                if delay > 0 and self.stop.wait(delay):
                    break
                next_wait = 12
                for asset, (markets, error) in zip(SERIES, pool.map(self.discover, SERIES)):
                    with self.lock:
                        now = time.time()
                        self.inactive = {ticker: until for ticker, until in self.inactive.items() if until > now}
                        self.discovery_error[asset] = error
                        if not error:
                            row = next((row for row in markets if row["ticker"] not in self.inactive
                                        and self.is_open(row, now)), None)
                            self.contracts[asset] = row
                        row = self.contracts.get(asset)
                        if row:
                            remaining = timestamp(row["close"]).timestamp() - now
                            if remaining > 0:
                                next_wait = min(next_wait, max(1, remaining + 0.1))
                        elif not error:
                            next_wait = min(next_wait, 4)
                self.wakeup.wait(next_wait)
                self.wakeup.clear()

    def active(self):
        now = time.time()
        with self.lock:
            return {row["ticker"] for row in self.contracts.values()
                    if self.is_open(row, now) and row["ticker"] not in self.inactive}

    def session(self, socket):
        command_id = 0
        desired, subscriptions, retiring = set(), {}, set()
        sent_at = None

        def send(command, params):
            nonlocal command_id
            command_id += 1
            socket.send(json.dumps({"id": command_id, "cmd": command, "params": params}))
            return command_id

        send("subscribe", {"channels": ["market_lifecycle_v2"]})
        if self.reference:
            self.reference.start(send, time.time())
        while not self.stop.is_set():
            if self.reference:
                from atlas_feed_watchdog import resubscribe_reference
                recovery = self.reference_watchdog.poll(self.reference)
                if recovery:
                    if recovery.action == 'reconnect':
                        raise RecoverStream('Reference watchdog: ' + recovery.reason)
                    resubscribe_reference(self.reference, recovery, send, time.time())
            selected = self.active()
            if sent_at is not None and time.monotonic() - sent_at > 10:
                raise RecoverStream("Kalshi subscription acknowledgement timed out")
            if selected != desired and sent_at is None:
                if subscriptions:
                    retiring = set(subscriptions.values())
                    send("unsubscribe", {"sids": sorted(retiring)})
                    subscriptions.clear()
                    sent_at = time.monotonic()
                else:
                    desired = selected
                    with self.lock:
                        self.reset()
                    if desired:
                        send("subscribe", {"channels": MARKET_CHANNELS,
                                           "market_tickers": sorted(desired)})
                        sent_at = time.monotonic()
            message = self.receive(socket, allow_errors=True)
            if not message:
                continue
            if self.reference and self.reference.apply(message, send, time.time()):
                continue
            if message.get("type") == "error":
                raise RecoverStream("Exchange rejected the market subscription")
            if message.get("type") == "subscribed":
                subscription = message.get("msg", {})
                channel, sid = subscription.get("channel"), subscription.get("sid")
                if channel in MARKET_CHANNELS and isinstance(sid, int):
                    subscriptions[channel] = sid
                    if len(subscriptions) == len(MARKET_CHANNELS):
                        sent_at = None
            elif message.get("type") == "unsubscribed":
                sid = message.get("sid", message.get("msg", {}).get("sid"))
                if sid in retiring:
                    retiring.remove(sid)
                    if not retiring:
                        sent_at = None
                        desired.clear()
            elif message.get("type") == "market_lifecycle_v2":
                self.apply(message, time.time(), selected)
            elif message.get("sid") in subscriptions.values():
                self.apply(message, time.time(), selected)

    def apply(self, message, received, desired):
        kind, payload = message.get("type"), message.get("msg")
        if not isinstance(payload, dict):
            return
        ticker = payload.get("market_ticker")
        if not isinstance(ticker, str) or not ticker.startswith(tuple(f"{s}-" for s in SERIES.values())):
            return
        with self.lock:
            if kind == "market_lifecycle_v2":
                event_type = payload.get("event_type")
                if event_type in ("deactivated", "determined", "settled"):
                    self.inactive[ticker] = received + 3600
                elif event_type == "activated":
                    self.inactive.pop(ticker, None)
                self.wakeup.set()
                return
            if ticker not in desired:
                return
            if kind == "ticker":
                self.tickers[ticker] = event(payload, payload, received)
                asset = next((asset for asset, series in SERIES.items() if ticker.startswith(series + "-")), None)
                if asset is not None:
                    self.record_latency(asset, payload, received)
            elif kind == "trade":
                observation = event(payload, payload, received)
                self.trades[ticker] = observation
                if self.volume:
                    trade = normalize("Kalshi", payload, observation["source"], received)
                    if trade is not None:
                        if ticker not in self.tapes:
                            self.tapes[ticker] = TradeTape("Kalshi")
                        self.tapes[ticker].observe(trade)
                count = decimal(payload.get("count_fp"))
                trade_id, side = payload.get("trade_id"), payload.get("taker_side")
                if (self.research and isinstance(trade_id, str) and count is not None and count > 0
                        and side in ("yes", "no") and observation["source"] is not None):
                    flow = self.trade_flow.setdefault(ticker, deque(maxlen=256))
                    if not any(item[0] == trade_id for item in flow):
                        flow.append((trade_id, observation["source"], received,
                                     float(count) if side == "yes" else -float(count)))
            elif kind in ("orderbook_snapshot", "orderbook_delta"):
                sid, seq = message.get("sid"), message.get("seq")
                if not isinstance(seq, int) or not isinstance(sid, int):
                    raise RecoverStream("Kalshi book sequence unavailable")
                previous = self.sequences.get(sid)
                if previous is not None and seq <= previous:
                    return
                if previous is not None and seq != previous + 1:
                    raise RecoverStream("Kalshi book sequence gap")
                self.sequences[sid] = seq
                if kind == "orderbook_snapshot":
                    self.book_flow.pop(ticker, None)
                    self.books[ticker] = (levels(payload.get("yes_dollars_fp", []), 1),
                                          levels(payload.get("no_dollars_fp", []), 1),
                                          event(None, payload, received))
                elif ticker in self.books:
                    yes, no, _ = self.books[ticker]
                    price, delta = decimal(payload.get("price_dollars")), decimal(payload.get("delta_fp"))
                    side = payload.get("side")
                    if price is None or not 0 <= price <= 1 or delta is None or side not in ("yes", "no"):
                        raise RecoverStream("Invalid Kalshi book update")
                    previous_top = self.research_top(yes, no) if self.research else None
                    book = yes if side == "yes" else no
                    total = book.get(price, 0) + delta
                    if total < 0:
                        raise RecoverStream("Kalshi order book lost a price level")
                    if total:
                        book[price] = total
                    else:
                        book.pop(price, None)
                    observation = event(None, payload, received)
                    self.books[ticker] = (yes, no, observation)
                    latest_top = self.research_top(yes, no) if previous_top else None
                    if previous_top and latest_top and observation["source"] is not None:
                        from oracle_quant_math import order_flow
                        flow = self.book_flow.setdefault(ticker, deque(maxlen=256))
                        flow.append((observation["source"], received, order_flow(previous_top, latest_top)))

    def reference_ticks(self, index, now):
        if self.reference is None or not self.connected:
            return []
        return self.reference.view(index, now)

    def reference_chart_ticks(self, index, now):
        if self.reference is None or not self.connected:
            return []
        read = getattr(self.reference, "chart_view", self.reference.view)
        return read(index, now)

    def reference_diagnostics(self, index, now):
        if self.reference is None:
            return []
        rows = self.reference.diagnostics(index, now.timestamp(), self.connected, self.error)
        for row in rows:
            row.update(self.reference_watchdog.diagnostics(row["Channel"]))
            row["Socket reconnects"] = max(0, self.connections - 1)
        return rows

    def micro_view(self, ticker, now):
        with self.lock:
            tape = self.tapes.get(ticker)
            return tape.micro_view(now) if self.connected and tape else None

    @staticmethod
    def research_top(yes, no):
        if not yes or not no:
            return None
        bid, no_bid = max(yes), max(no)
        ask = 1 - no_bid
        if not 0 < bid <= ask:
            return None
        return float(bid), float(ask), float(yes[bid]), float(no[no_bid])

    @staticmethod
    def research_book(yes, no, book, now):
        if (not book or not yes or not no or book["source"] is None
                or not 0 <= now - book["received"] <= 2):
            return None
        from oracle_quant_math import book_features

        bid, no_bid = max(yes), max(no)
        try:
            features = book_features(float(bid), float(1 - no_bid),
                                     float(yes[bid]), float(no[no_bid]))
        except ValueError:
            return None
        bid_depth = sum(yes[key] for key in sorted(yes, reverse=True)[:5])
        ask_depth = sum(no[key] for key in sorted(no, reverse=True)[:5])
        bid_depth_10 = sum(yes[key] for key in sorted(yes, reverse=True)[:10])
        ask_depth_10 = sum(no[key] for key in sorted(no, reverse=True)[:10])
        total_depth_10 = bid_depth_10 + ask_depth_10
        return {**features, "imbalance_10": float((bid_depth_10 - ask_depth_10) / total_depth_10),
                "top_depth_share": float((yes[bid] + no[no_bid]) / total_depth_10),
                "yes_bid": float(bid), "no_bid": float(no_bid),
                "bid_size": float(yes[bid]), "ask_size": float(no[no_bid]),
                "bid_depth_5": float(bid_depth), "ask_depth_5": float(ask_depth),
                "imbalance_5": float((bid_depth - ask_depth) / (bid_depth + ask_depth)),
                "source": book["source"], "received": book["received"]}

    def view(self, asset, now=None):
        now = time.time() if now is None else now
        with self.lock:
            contract = self.contracts.get(asset)
            if not self.is_open(contract, now) or contract["ticker"] in self.inactive:
                return {"contract": None, "status": "Connecting" if self.connected else "Disconnected",
                        "error": self.error or self.discovery_error.get(asset, "")}
            ticker = contract["ticker"]
            yes, no, book = self.books.get(ticker, ({}, {}, None))
            quote = self.tickers.get(ticker)
            observation = book or quote
            status = health(self.connected, observation, now)
            bid_yes = max(yes, default=None)
            bid_no = max(no, default=None)
            if book is not None:
                yes_bid, no_bid = bid_yes, bid_no
                yes_ask = 1 - bid_no if bid_no is not None else None
                no_ask = 1 - bid_yes if bid_yes is not None else None
            elif quote:
                yes_bid = decimal(quote["value"].get("yes_bid_dollars"))
                yes_ask = decimal(quote["value"].get("yes_ask_dollars"))
                no_bid = 1 - yes_ask if yes_ask is not None else None
                no_ask = 1 - yes_bid if yes_bid is not None else None
            else:
                yes_bid = yes_ask = no_bid = no_ask = None
            prices = {k: float(v) if v is not None and 0 <= v <= 1 else None
                      for k, v in (("yes_bid", yes_bid), ("yes_ask", yes_ask),
                                   ("no_bid", no_bid), ("no_ask", no_ask))}
            depth = None
            if book and yes and no and health(self.connected, book, now) == "Live":
                depth = {side: float(sum(levels[key] for key in sorted(levels, reverse=True)[:5]))
                         for side, levels in (("yes", yes), ("no", no))}
            raw_volume = decimal(quote["value"].get("volume_fp")) if quote else None
            volume = ({"volume": float(raw_volume), "source": quote["source"], "received": quote["received"]}
                      if raw_volume is not None and raw_volume >= 0 and self.connected else None)
            research = self.research_book(yes, no, book, now) if self.research and status == "Live" else None
            if research:
                flows = [(source, value) for source, received, value in self.book_flow.get(ticker, ())
                         if now - 5 <= source <= received <= now]
                trades = [(source, signed) for _, source, received, signed in self.trade_flow.get(ticker, ())
                          if now - 5 <= source <= received <= now]
                signed_volumes = [signed for _, signed in trades]
                research.update({"flow_as_of": now,
                                 "ofi_age": now - max(source for source, _ in flows) if flows else None,
                                 "trade_age": now - max(source for source, _ in trades) if trades else None,
                                 "observed_ofi_5s": sum(value for _, value in flows) if flows else None,
                                 "trade_intensity_5s": len(trades) / 5 if trades else None,
                                 "buy_volume_5s": sum(max(0, signed) for signed in signed_volumes) if trades else None,
                                 "sell_volume_5s": sum(max(0, -signed) for signed in signed_volumes) if trades else None,
                                 "signed_trade_volume_5s": sum(signed_volumes) if trades else None,
                                 "largest_observed_trade_5s": max(map(abs, signed_volumes)) if trades else None})
            tape = self.tapes.get(ticker)
            volume_data = tape.view(now) if self.connected and tape else None
            if self.volume and research:
                from oracle_leviathan import liquidity

                history = self.depth_history.setdefault(ticker, deque(maxlen=15))
                snapshot = liquidity(history, research, now)
                if volume_data:
                    volume_data["liquidity"] = snapshot
            return {"contract": dict(contract), "status": status, "event": observation,
                    "book_event": book, "ticker_event": quote,
                    "leviathan": volume_data,
                    "research_book": research,
                    "volume_observation": volume, "depth_5": depth,
                    "trade": self.trades.get(ticker), "error": self.error, **prices}
