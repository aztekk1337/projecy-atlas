"""Bounded, causal observations for Oracle Prime. The production forecast stays independent."""

from dataclasses import dataclass
import math
from statistics import median

VERSION = "oracle-prime-v1"
LAYERS = ("Quant", "Vision", "Flow", "Pulse", "Nexus", "Chaos", "Spectre",
          "Foresight", "Memory", "Evolution")


@dataclass(frozen=True)
class Bar:
    start: int
    open: float
    high: float
    low: float
    close: float


def index_bars(ticks, at, interval):
    """Aggregate completed CF index bars from the same points displayed on TradingView."""
    if interval not in (5, 15, 60):
        raise ValueError("unsupported index bar interval")
    points = {}
    for tick in ticks[-360:]:
        source = tick["source_ms"] / 1000
        price = float(tick["price"])
        if at - 360 <= source <= tick["received"] <= at and math.isfinite(price) and price > 0:
            second = int(source)
            previous = points.get(second)
            if previous is None or source > previous[0]:
                points[second] = (source, price)
    result = []
    for start in sorted({second - second % interval for second in points}):
        if start + interval > at or any(second not in points for second in range(start, start + interval)):
            continue
        prices = [points[second][1] for second in range(start, start + interval)]
        result.append(Bar(start, prices[0], max(prices), min(prices), prices[-1]))
    return result


def chart_structure(bars, interval, at):
    """Compare the latest complete bar with its prior contiguous four-bar range."""
    if len(bars) < 5 or at - bars[-1].start - interval > 2 * interval:
        return None
    window = bars[-5:]
    if any(right.start - left.start != interval for left, right in zip(window, window[1:])):
        return None
    *prior, current = window
    support = min(bar.low for bar in prior)
    resistance = max(bar.high for bar in prior)
    span = current.high - current.low
    body = abs(current.close - current.open)
    event = "Inside prior range"
    if current.close > resistance:
        event = "Close above prior resistance"
    elif current.close < support:
        event = "Close below prior support"
    elif current.high > resistance and current.low < support:
        event = "Both range boundaries tested"
    elif current.high > resistance:
        event = "Upside breakout rejected"
    elif current.low < support:
        event = "Downside breakout rejected"
    upper = current.high - max(current.open, current.close)
    lower = min(current.open, current.close) - current.low
    candle = "Flat" if not span else "Small body" if body <= .1 * span else (
        "Long lower wick" if lower >= 2 * body and lower > upper else
        "Long upper wick" if upper >= 2 * body and upper > lower else
        "Up candle" if current.close > current.open else "Down candle")
    history = [current]
    for bar in reversed(bars[:-1]):
        if history[-1].start - bar.start != interval:
            break
        history.append(bar)
    return {"support": support, "resistance": resistance, "event": event,
            "candle_shape": candle, "rsi_divergence": rsi_divergence(list(reversed(history))),
            "body_fraction": body / span if span else None,
            "trend_per_bar": sum((i - 2) * bar.close for i, bar in enumerate(window)) / 10,
            "age_seconds": at - current.start - interval}


def rsi_divergence(bars):
    """Compare RSI at two confirmed local price pivots using only completed bars."""
    if len(bars) < 17:
        return None

    def rsi(i):
        delta = [bars[j].close - bars[j - 1].close for j in range(i - 13, i + 1)]
        magnitude = sum(map(abs, delta))
        return 100 * sum(max(0, change) for change in delta) / magnitude if magnitude else None

    for side, label in ((1, "Bearish RSI divergence"), (-1, "Bullish RSI divergence")):
        pivots = [i for i in range(14, len(bars) - 1)
                  if side * bars[i].close > side * max(
                      (bars[i - 1].close, bars[i + 1].close), key=lambda price: side * price)]
        if len(pivots) >= 2:
            a, b = pivots[-2:]
            ra, rb = rsi(a), rsi(b)
            if ra is not None and rb is not None and side * (bars[b].close - bars[a].close) > 0 and side * (rb - ra) < 0:
                return label
    return None


def quote_divergence(terms, quote, probability, at):
    observation = quote.get("event") or {}
    source, receipt = observation.get("source"), observation.get("received")
    bid, ask = quote.get("yes_bid"), quote.get("yes_ask")
    if (probability is None or quote.get("status") != "Live"
            or (quote.get("contract") or {}).get("ticker") != terms.ticker
            or source is None or receipt is None or not at - 3 <= source <= receipt <= at
            or bid is None or ask is None or not 0 <= bid <= ask <= 1):
        return None
    midpoint = (bid + ask) / 2
    return {"midpoint": midpoint, "difference": probability - midpoint, "spread": ask - bid}


def anomaly(bars, interval):
    """Robust outlier magnitude for consecutive log returns, with no fitted threshold."""
    tail = bars[-9:]
    if len(tail) < 9 or any(b.start - a.start != interval for a, b in zip(tail, tail[1:])):
        return None
    changes = [math.log(b.close / a.close) for a, b in zip(tail, tail[1:])]
    center = median(changes[:-1])
    mad = median(abs(x - center) for x in changes[:-1])
    return (changes[-1] - center) / (1.4826 * mad) if mad else None


def prime_snapshot(terms, ticks, quote, estimate, now):
    at = now.timestamp()
    p = estimate.get("probability_yes")
    # Use only the independent statistical models already produced by Atlas.
    simulation = estimate.get("simulation") or {}
    estimates = {name: value for name, value in {
        "Gaussian": p, "Student-t Monte Carlo": simulation.get("probability_yes"),
        "Gaussian Monte Carlo": simulation.get("gaussian_probability_yes"),
    }.items() if value is not None}
    structures, jump = {}, None
    source_ms = estimate.get("source_ms")
    if source_ms is not None and 0 <= at - source_ms / 1000 <= 3:
        for interval in (5, 15, 60):
            bars = index_bars(ticks, at, interval)
            structure = chart_structure(bars, interval, at)
            if structure is not None:
                structures[str(interval)] = structure
                if interval == 5:
                    jump = anomaly(bars, interval)
    measured = (estimate.get("factors") or {}).get("measured", {})
    flow = [name for name, item in measured.items()
            if item["source"] in {"Kalshi order book", "Kalshi book events", "Kalshi executed trades"}]
    spread = max(estimates.values()) - min(estimates.values()) if len(estimates) >= 2 else None
    return {"version": VERSION, "structure": structures, "robust_return_score": jump,
            "independent_models": estimates, "model_disagreement": spread, "flow_factors": flow,
            "market_comparison": quote_divergence(terms, quote, p, at)}


def probability_motion(points):
    """Return per-second velocity and acceleration from distinct forecast source times."""
    if len(points) < 2:
        return None
    left, right = points[-2:]
    elapsed = right[0] - left[0]
    if not 0 < elapsed <= 3:
        return None
    velocity = (right[1] - left[1]) / elapsed
    acceleration = None
    if len(points) >= 3:
        prior = points[-3]
        first = left[0] - prior[0]
        if 0 < first <= 3:
            acceleration = 2 * (velocity - (left[1] - prior[1]) / first) / (elapsed + first)
    return velocity, acceleration


def attach_prime(terms, ticks, quote, estimate, now):
    """Keep a failed shadow observation isolated from live forecasts and archives."""
    import logging
    import os

    if os.environ.get("ATLAS_ORACLE_PRIME_ENABLED", "true").lower() != "true":
        return
    try:
        estimate["prime"] = prime_snapshot(terms, ticks, quote, estimate, now)
    except (ArithmeticError, KeyError, TypeError, ValueError) as exc:
        logging.getLogger(__name__).warning("Oracle Prime observation unavailable: %s", type(exc).__name__)
