"""One-second executed-trade candles and research-only microstructure warnings."""

from collections import defaultdict
from statistics import median

VERSION = "microflow-v1"
LENGTH = 600


def candles(trades, end, exchange, verified_empty=()):
    """Use completed source seconds with receipt-time availability and a bounded lookback.

    A source without sequence-verified empty intervals supplies no empty seconds.
    No observation yields a whitespace item, never a synthetic flat OHLC bar.
    """
    decision = end
    end = int(end)
    groups = defaultdict(list)
    start = end - LENGTH
    for trade in trades:
        if start <= trade.source < end and trade.source <= trade.receipt <= decision:
            groups[int(trade.source)].append(trade)
    empty = set(verified_empty)
    result = []
    for second in range(start, end):
        group = groups.get(second)
        if not group:
            result.append({"time": second, "quality": "empty" if second in empty else "missing",
                           "volume": 0. if second in empty else None})
            continue
        ordered = sorted(group, key=lambda trade: (trade.source, trade.receipt, trade.identifier))
        prices = [trade.price if exchange != "Kalshi" or trade.direction > 0 else 1 - trade.price
                  for trade in ordered]
        volume = sum(trade.quantity if exchange == "Kalshi" else trade.notional for trade in ordered)
        result.append({"time": second, "quality": "observed", "open": prices[0], "high": max(prices),
                       "low": min(prices), "close": prices[-1], "volume": volume})
    return result


def features(bars):
    recent = bars[-36:]
    if len(recent) < 3 or any(bar["quality"] != "observed" for bar in recent[-3:]):
        return {}
    bodies = [bar["close"] - bar["open"] for bar in recent[-3:]]
    current = recent[-1]
    body = bodies[-1]
    span = current["high"] - current["low"]
    upper = current["high"] - max(current["open"], current["close"])
    lower = min(current["open"], current["close"]) - current["low"]
    sign = (body > 0) - (body < 0)
    streak = 0
    for bar in reversed(recent):
        if bar["quality"] != "observed" or not sign or (bar["close"] - bar["open"]) * sign <= 0:
            break
        streak += sign
    prior = [bar for bar in recent[:-1] if bar["quality"] == "observed"]
    scale = median([abs(bar["close"] - bar["open"]) for bar in prior]) if prior else 0.
    absolute_acceleration = abs(bodies[-1]) - 2 * abs(bodies[-2]) + abs(bodies[-3])
    structure = None
    if len(prior) >= 8 and all(bar["quality"] == "observed" for bar in recent[-9:]):
        band = recent[-9:-1]
        high, low = max(b["high"] for b in band), min(b["low"] for b in band)
        if current["high"] > high and current["close"] <= high and current["low"] >= low:
            structure = "Possible bull trap"
        elif current["low"] < low and current["close"] >= low and current["high"] <= high:
            structure = "Possible bear trap"
        elif current["close"] > high or current["close"] < low:
            structure = "Close outside prior micro range"
    return {"body_velocity": bodies[-1] - bodies[-2],
            "body_acceleration": bodies[-1] - 2 * bodies[-2] + bodies[-3],
            "absolute_body_acceleration": absolute_acceleration, "streak": streak,
            "wick": ("Upper-wick rejection" if upper >= .65 * span else
                     "Lower-wick rejection" if lower >= .65 * span else None) if span else None,
            "exhaustion": abs(streak) >= 3 and abs(bodies[-3]) > abs(bodies[-2]) > abs(body),
            "volume": current["volume"], "structure": structure,
            "abnormal_acceleration": bool(len(prior) >= 8 and scale > 0
                                          and abs(bodies[-1] - 2 * bodies[-2] + bodies[-3]) >= 4 * scale)}


def shock_events(quote, micro, at):
    flow = quote.get("leviathan") or {}
    if not flow or not 0 <= at - flow["source"] <= 3:
        flow = {}
    readings = micro.get("features", {}) if micro and 0 <= at - micro["source"] <= 3 else {}
    events = []
    change = flow.get("price_change_5s")
    # Kalshi price_change_5s is relative change in YES-equivalent executed price.
    if change is not None and abs(change) >= .15 and (flow.get("relative_5s") or 0) >= 2:
        events.append({"label": "Kalshi buying surge" if change > 0 else "Kalshi sell-off",
                       "evidence": f"Five-second YES trade price {change:+.1%}; volume {flow['relative_5s']:.1f}× prior window"})
    if flow.get("large_count", 0) > 0:
        events.append({"label": "Large executed trades",
                       "evidence": f"{flow['large_count']} prints above the prior observed size threshold"})
    depth = (flow.get("liquidity") or {}).get("depth_fraction_change")
    if depth is not None and depth <= -.35:
        events.append({"label": "Displayed liquidity depletion", "evidence": f"Five-level depth {depth:+.1%}"})
    if readings.get("abnormal_acceleration"):
        events.append({"label": "Abnormal candle acceleration",
                       "evidence": f"Second difference {readings['body_acceleration']:+.4g}"})
    if readings.get("structure"):
        events.append({"label": readings["structure"], "evidence": "Compared with eight prior observed one-second bars"})
    return events

def research_vector(row, decision):
    snapshot = row.get("microflow") or {}
    measured = snapshot.get("features") or {}
    source = snapshot.get("source")
    if snapshot.get("version") != VERSION or source is None or not 0 <= decision - source <= 3:
        return None
    from math import isfinite, copysign, log1p

    values = [measured.get(key) for key in ("streak", "body_acceleration", "volume")]
    if any(type(value) not in (float, int) or not isfinite(value) for value in values):
        return None
    return [copysign(log1p(abs(value)), value) for value in values]
