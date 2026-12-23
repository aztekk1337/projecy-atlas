"""Private, read-only presentation of existing Leviathan shadow observations."""
import math

from oracle_leviathan import VERSION, WINDOWS

WINDOW_VALUES = ("buy", "sell", "delta", "imbalance", "vwap", "intensity")
OBSERVATIONS = ("relative_5s", "acceleration_5s", "price_change_5s", "large_count",
                "large_delta", "profile_coverage_seconds")
DEPTH_VALUES = ("depth_fraction_change", "spread_change", "ofi", "imbalance_5")

def number(value):
    return value if type(value) in (float, int) and math.isfinite(value) else None

def numbers(row, keys):
    return {key:number(row.get(key)) for key in keys}

def waiting(exchange):
    return {"exchange": exchange, "status": "waiting", "source_ms": None, "valid_for_ms": 0}

def source_card(exchange, observation, now):
    if not isinstance(observation, dict) or observation.get("version") != VERSION or observation.get("exchange") != exchange:
        return waiting(exchange)
    source, received = number(observation.get("source")), number(observation.get("received"))
    if source is None or received is None or not now - 3 < source <= received <= now:
        return waiting(exchange)
    windows = observation.get("windows") or {}
    profile = observation.get("profile") or {}
    card = {
        "exchange": exchange, "status": "fresh", "source_ms": int(source*1000),
        "valid_for_ms": max(0, min(3000, int((source+3-now)*1000))),
        "unit": "contracts" if exchange == "Kalshi" else "USD notional",
        "windows": {str(w):numbers(windows[str(w)], WINDOW_VALUES) for w in WINDOWS if isinstance(windows.get(str(w)), dict)},
        **numbers(observation, OBSERVATIONS),
        "divergence": observation.get("divergence") is True,
        "absorption": observation.get("absorption") if observation.get("absorption") in
                      ("Possible seller absorption", "Possible buyer absorption") else None,
        "exhaustion": str(observation.get("exhaustion") or "")[:80] or None,
        "profile": ({"bins":[numbers(row, ("low","high","positive","negative"))
                            for row in profile.get("bins", [])[:12] if isinstance(row, dict)],
                     **numbers(profile, ("step","total_bins","total_volume"))} if profile else None),
        "liquidity": numbers(observation["liquidity"], DEPTH_VALUES) if isinstance(observation.get("liquidity"),dict) else None,
        "large": [],
    }
    for trade in (observation.get("large") or [])[-5:]:
        if not isinstance(trade,dict):
            continue
        t, r = number(trade.get("source")), number(trade.get("receipt"))
        if t is None or r is None or not now-15 <= t <= r <= now or trade.get("side") not in (-1, 1):
            continue
        card["large"].append({"source_ms":int(t*1000), "side":trade["side"],
                             **numbers(trade, ("price","notional","quantity"))})
    return card

def leviathan_shadow(asset, ticker, quote, spot_streams, now):
    contract = quote.get("contract") or {}
    cards = [source_card("Kalshi", quote.get("leviathan") if contract.get("ticker") == ticker else None, now)]
    for exchange, stream in spot_streams.items():
        if exchange not in ("Coinbase", "Kraken"):
            continue
        try:
            cards.append(source_card(exchange, stream.volume_view(asset, now), now))
        except (AttributeError, ArithmeticError, KeyError, TypeError, ValueError):
            cards.append(waiting(exchange))
    return {"mode":"shadow", "forecast_weight":0, "sources":cards}

def age_leviathan(shadow, now_ms):
    """Recheck source time at request, separately from CF index and quotes."""
    cards = []
    for source in shadow["sources"]:
        at = source["source_ms"]
        age = now_ms - at if at is not None else None
        cards.append({**source, "valid_for_ms":max(0, int(3000-age))}
                     if age is not None and 0 <= age < 3000 else waiting(source["exchange"]))
    return {**shadow, "sources":cards}
