"""Coinbase distance guide for an open Kalshi 15-minute window.

This is not the CF Benchmarks settlement and it never places an order.
"""

import json
import math
import time
from urllib.request import Request, urlopen

_CACHE = {}


def normal_cdf(z):
    sign = -1 if z < 0 else 1
    x = abs(z) / math.sqrt(2)
    t = 1 / (1 + 0.3275911 * x)
    erf = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * math.exp(-x * x)
    return 0.5 * (1 + sign * erf)


def minute_sigma(closes):
    returns = [math.log(b / a) for a, b in zip(closes, closes[1:]) if a > 0 and b > 0]
    if len(returns) < 8:
        return None
    mean = sum(returns) / len(returns)
    variance = sum((value - mean) ** 2 for value in returns) / (len(returns) - 1)
    return math.sqrt(variance)


def distance_guide(price, strike, sigma, minutes_left):
    if not all(isinstance(value, (int, float)) and math.isfinite(value) and value > 0 for value in (price, strike, sigma)):
        return None
    if not isinstance(minutes_left, (int, float)) or not math.isfinite(minutes_left) or minutes_left <= 0:
        return None
    remain = max(minutes_left, 0.35)
    scale = max(sigma * math.sqrt(remain), 0.0002)
    probability = min(0.9, max(0.1, normal_cdf(math.log(price / strike) / scale)))
    return {"probability_yes": probability, "gap": price - strike}


def _price(asset, opener):
    url = f"https://api.exchange.coinbase.com/products/{asset}-USD/ticker"
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "ProjectAtlas/2"})
    with opener(request, timeout=5) as response:
        payload = json.loads(response.read(100_000))
    price = float(payload["price"])
    return price if math.isfinite(price) and price > 0 else None


def _closes(asset):
    from pandas import Timedelta, Timestamp

    from oracle_feed import fetch_page

    end = Timestamp.now(tz="UTC").floor("min")
    frame = fetch_page(asset, end - Timedelta(minutes=70), end)
    if frame.empty:
        return []
    return [float(value) for value in frame.Close.tolist()]


def public_research(asset, terms, now, opener=urlopen):
    """Return a labeled YES probability, or None when the public guide cannot be built."""
    if terms is None or not terms.opened <= now < terms.closes:
        return None
    key = (asset, terms.ticker)
    cached = _CACHE.get(key)
    if opener is urlopen and cached and time.time() - cached[0] < 20:
        return cached[1]
    try:
        price = _price(asset, opener)
        sigma = minute_sigma(_closes(asset))
        guide = distance_guide(price, float(terms.target), sigma, (terms.closes - now).total_seconds() / 60)
    except Exception:
        guide = None
    if guide is None:
        return None
    result = {
        "source": "coinbase-guide",
        "probability_yes": guide["probability_yes"],
        "reason": (
            f"Coinbase guide · {guide['gap']:+.2f} USD versus the Kalshi reference. "
            "Not the CF Benchmarks settlement. Enter the trade yourself on Kalshi."
        ),
    }
    if opener is urlopen:
        _CACHE[key] = (time.time(), result)
    return result
