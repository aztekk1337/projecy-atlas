"""Bounded trade-only pressure statistics. Exchange units stay separate."""

from bisect import bisect_left
from collections import OrderedDict, deque
from dataclasses import dataclass
import math

WINDOWS = (1, 5, 15, 30, 60, 180, 300, 900)
VERSION = "leviathan-v1"


@dataclass(frozen=True, slots=True)
class Trade:
    identifier: str
    source: float
    receipt: float
    price: float
    quantity: float
    direction: int
    notional: float


def normalize(exchange, row, source, receipt):
    """Map to base-asset aggressor or YES-direction contract pressure."""
    if source is None or not math.isfinite(source) or not 0 < source <= receipt <= source + 3:
        return None
    if exchange == "Coinbase":
        # Exchange 'match' carries maker side; 'last_match' is a replay.
        if row.get("type") != "match":
            return None
        raw_side, units = row.get("side"), {"sell": 1, "buy": -1}
        quantity, price = row.get("size"), row.get("price")
    elif exchange == "Kraken":
        raw_side, units = row.get("side"), {"buy": 1, "sell": -1}
        quantity, price = row.get("qty"), row.get("price")
    elif exchange == "Kalshi":
        raw_side, units = row.get("taker_outcome_side", row.get("taker_side")), {"yes": 1, "no": -1}
        quantity = row.get("count_fp")
        price = row.get(f"{raw_side}_price_dollars")
    else:
        raise ValueError("Unknown trade source")
    identifier = row.get("trade_id")
    if type(identifier) not in (str, int) or not str(identifier) or raw_side not in units:
        return None
    try:
        price, quantity = float(price), float(quantity)
    except (ValueError, TypeError, OverflowError):
        return None
    notional = price * quantity
    if (not 0 < price or not 0 < quantity or not math.isfinite(notional)
            or (exchange == "Kalshi" and price > 1)):
        return None
    return Trade(str(identifier), source, receipt, price, quantity, units[raw_side], notional)


class TradeTape:
    """Record each trade separately; revoke coverage when the memory bound is hit."""

    def __init__(self, exchange, limit=24000):
        self.exchange = exchange
        self.limit = limit
        self.rows = deque()
        self.ids = OrderedDict()
        self.sizes = deque(maxlen=512)
        self.large = deque(maxlen=40)
        self.start = None
        self.latest = None
        self.threshold = None
        self.threshold_second = None

    def observe(self, trade):
        if trade is None or trade.identifier in self.ids:
            return False
        # Drop prints that would arrive outside a short reordering interval.
        if self.latest is not None and trade.source < self.latest - 3:
            return False
        self.latest = max(trade.source, self.latest or trade.source)
        if self.start is None:
            self.start = trade.receipt
        self.ids[trade.identifier] = None
        while len(self.ids) > self.limit:
            self.ids.popitem(last=False)
        if len(self.rows) >= self.limit:
            self.start = max(self.start, self.rows.popleft().receipt)
        while self.rows and self.rows[0].receipt < trade.receipt - 901:
            self.rows.popleft()
        second = int(trade.receipt)
        size = trade.quantity if self.exchange == "Kalshi" else trade.notional
        if self.threshold_second != second:
            self.threshold_second = second
            history = sorted(value for source, value in self.sizes if trade.receipt - 900 <= source < second)
            self.threshold = history[math.ceil(.99 * len(history)) - 1] if len(history) >= 100 else None
        if self.threshold is not None and size > self.threshold:
            self.large.append(trade)
        self.sizes.append((trade.receipt, size))
        self.rows.append(trade)
        return True

    def micro_view(self, now):
        from oracle_microflow import VERSION, candles, features

        if self.latest is None or not 0 <= now - self.latest <= 3:
            return None
        bars = candles(self.rows, now, self.exchange)
        return {"version": VERSION, "source": self.latest, "unit": "contracts" if self.exchange == "Kalshi"
                else "USD notional", "bars": bars, "features": features(bars)}

    def view(self, now):
        if self.latest is None or not 0 <= now - self.latest <= 3:
            return None
        amounts = [[0., 0., 0., 0., 0] for _ in WINDOWS]
        prior = prior_delta = 0.
        prices, prior_prices, profile_trades = [], [], []
        future_or_latest = None
        latest_receipt = 0.
        for trade in self.rows:
            if not trade.source <= trade.receipt <= now:
                continue
            age = now - trade.source
            display_price = trade.price if self.exchange != "Kalshi" or trade.direction > 0 else 1 - trade.price
            if age <= 5:
                prices.append((trade.source, display_price))
            elif age <= 10:
                prior_prices.append((trade.source, display_price))
            future_or_latest = max(trade.source, future_or_latest or trade.source)
            latest_receipt = max(latest_receipt, trade.receipt)
            volume = trade.quantity if self.exchange == "Kalshi" else trade.notional
            if 5 < age <= 10:
                prior += volume
                prior_delta += trade.direction * volume
            if age <= 60:
                profile_trades.append((display_price, trade.direction, volume))
            index = bisect_left(WINDOWS, age)
            if index < len(WINDOWS):
                stats = amounts[index]
                stats[0 if trade.direction > 0 else 1] += volume
                stats[2] += trade.quantity
                stats[3] += (trade.quantity - trade.notional
                             if self.exchange == "Kalshi" and trade.direction < 0 else trade.notional)
                stats[4] += 1
        if future_or_latest is None or not 0 <= now - future_or_latest <= 3:
            return None
        windows = {}
        buy = sell = quantity = turnover = count = 0.
        for window, (b, s, q, dollars, trades) in zip(WINDOWS, amounts):
            buy, sell, quantity, turnover, count = buy + b, sell + s, quantity + q, turnover + dollars, count + trades
            if self.start > now - window:
                break
            total = buy + sell
            windows[str(window)] = {"buy": buy, "sell": sell, "delta": buy - sell,
                                    "imbalance": (buy - sell) / total if total else None,
                                    "vwap": turnover / quantity if quantity else None,
                                    "intensity": count / window}
        short = windows.get("5")
        recent_volume = short["buy"] + short["sell"] if short else None
        large = [trade for trade in self.large if now - 15 <= trade.source <= trade.receipt <= now]
        change = price_change(prices)
        earlier_change = price_change(prior_prices)
        delta = short["delta"] if short else None
        relative = recent_volume / prior if self.start <= now - 10 and prior and recent_volume is not None else None
        pressure = short["imbalance"] if short else None
        absorption = None
        if (relative is not None and relative >= 2 and pressure is not None and abs(pressure) >= .6
                and change is not None and change * pressure <= 0):
            absorption = "Possible seller absorption" if pressure > 0 else "Possible buyer absorption"
        exhaustion = exhaustion_warning(prior, prior_delta, earlier_change, recent_volume, pressure, change) if self.start <= now - 10 else None
        profile = volume_profile(profile_trades, self.exchange, prices[-1][1] if prices else None)
        last_price = None
        if prices:
            last_price = sorted(prices)[-1][1]
        elif self.rows:
            latest = self.rows[-1]
            last_price = latest.price if self.exchange != "Kalshi" or latest.direction > 0 else 1 - latest.price
        change_15 = None
        window_15 = windows.get("15")
        if window_15 and last_price:
            path = self.price_path(now, 15)
            if len(path) >= 2 and path[0][1] > 0:
                change_15 = (path[-1][1] - path[0][1]) / path[0][1]
        return {"version": VERSION, "exchange": self.exchange, "source": future_or_latest,
                "received": latest_receipt,
                "unit": "contracts" if self.exchange == "Kalshi" else "USD notional",
                "windows": windows, "relative_5s": relative, "absorption": absorption,
                "acceleration_5s": (recent_volume-prior) / 5 if self.start <= now - 10 and recent_volume is not None else None,
                "price_change_5s": change, "price_change_15s": change_15, "last_price": last_price,
                "exhaustion": exhaustion,
                "profile": profile, "profile_coverage_seconds": min(60., now - self.start),
                "divergence": change is not None and delta is not None and change * delta < 0,
                "large_count": len(large), "large_delta": sum(
                    trade.direction * (trade.quantity if self.exchange == "Kalshi" else trade.notional) for trade in large),
                "large": [{"id": trade.identifier, "source": trade.source, "receipt": trade.receipt,
                           "price": trade.price, "notional": trade.notional, "quantity": trade.quantity,
                           "side": trade.direction} for trade in large[-5:]]}

    def price_path(self, now, lookback=30):
        """Causal last-trade prices for lead-lag research. Raw IDs are omitted."""
        points = []
        for trade in self.rows:
            if trade.source <= trade.receipt <= now and 0 <= now - trade.source <= lookback:
                price = trade.price if self.exchange != "Kalshi" or trade.direction > 0 else 1 - trade.price
                points.append((trade.source, price))
        return points


def price_change(points):
    if len(points) < 2:
        return None
    ordered = sorted(points)
    return (ordered[-1][1] - ordered[0][1]) / ordered[0][1] if ordered[0][1] > 0 else None


def exhaustion_warning(prior, prior_delta, prior_move, recent, pressure, move):
    """Require previous directional price and flow, then reduced current participation."""
    if (not prior or recent is None or pressure is None or prior_move is None or move is None
            or abs(prior_delta) / prior < .6 or prior_move * prior_delta <= 0 or recent > .6 * prior):
        return None
    sign = 1 if prior_delta > 0 else -1
    if pressure * sign > .2 or move * sign > abs(prior_move) * .25:
        return None
    return "Possible buying exhaustion" if sign > 0 else "Possible selling exhaustion"


def volume_profile(trades, exchange, reference):
    """Aggregate observed 60-second prints into a bounded price-level profile."""
    if not trades or reference is None or reference <= 0:
        return None
    step = .01 if exchange == "Kalshi" else max(.000001, reference * .0005)
    levels = {}
    for price, side, volume in trades:
        key = math.floor(price / step + 1e-9)
        bucket = levels.setdefault(key, [0., 0.])
        bucket[0 if side > 0 else 1] += volume
    top = sorted(levels, key=lambda key: (-sum(levels[key]), key))[:12]
    rows = [{"low": key * step, "high": (key + 1) * step,
             "positive": levels[key][0], "negative": levels[key][1]} for key in sorted(top)]
    return {"bins": rows, "step": step, "total_bins": len(levels),
            "total_volume": sum(sum(amounts) for amounts in levels.values())}


def liquidity(history, book, now):
    """Same-contract displayed depth changes, never classified as executed trades."""
    if not 0 <= now - book["source"] <= 3 or not book["source"] <= book["received"] <= now:
        return None
    depth = book["bid_depth_5"] + book["ask_depth_5"]
    stamp = book["source"]
    prior = next((entry for entry in reversed(history) if 5 <= stamp - entry[0] <= 10), None)
    if not history or int(stamp) > int(history[-1][0]):
        history.append((stamp, depth, book["spread"]))
    return {"depth_fraction_change": (depth - prior[1]) / prior[1] if prior and prior[1] else None,
            "spread_change": book["spread"] - prior[2] if prior else None,
            "ofi": book.get("observed_ofi_5s"), "imbalance_5": book.get("imbalance_5")}


def checkpoint_snapshot(quote, now, ticker):
    """Export only bounded numeric candidates, never individual trade IDs."""
    trade = quote.get("leviathan") or {}
    if ((quote.get("contract") or {}).get("ticker") != ticker or not trade
            or not 0 <= now - trade["source"] <= 3):
        return None
    short = trade["windows"].get("5") or {}
    return {"version": VERSION, "source": trade["source"],
            "pressure": short.get("imbalance"), "intensity": short.get("intensity"),
            "relative": trade.get("relative_5s"), "acceleration": trade.get("acceleration_5s"),
            "large_count": trade["large_count"], "large_delta": trade["large_delta"],
            **(trade.get("liquidity") or {})}


RESEARCH_FIELDS = (
    ("pressure", "intensity", "relative", "acceleration"),
    ("depth_fraction_change", "spread_change", "ofi", "imbalance_5"),
    ("large_count", "large_delta"),
)


def research_features(row, at, group=(0, 1, 2)):
    observation = row.get("leviathan") or {}
    if (observation.get("version") != VERSION or not 0 <= at - observation["source"] <= 3
            or observation.get("pressure") is None):
        return None
    values = []
    for index in group:
        for key in RESEARCH_FIELDS[index]:
            value = observation.get(key)
            valid = value is not None and math.isfinite(value)
            values.extend((math.copysign(math.log1p(abs(value)), value) if valid else 0., float(valid)))
    return values
