"""Point-in-time factor measurements for Atlas settlement research."""

import math

import numpy as np

REGISTRY_VERSION = "atlas-factors-v1"
GROUPS = {
    "Contract mathematics": ("Distance to target", "Time remaining", "Gaussian probability",
        "Student-t probability", "Gaussian Monte Carlo probability", "Partial settlement average",
        "Required remaining average", "Probability sensitivity"),
    "Momentum": ("1-second return", "5-second return", "15-second return", "30-second return",
        "1-minute return", "3-minute return", "5-minute return", "Price acceleration"),
    "Technical analysis": ("RSI", "MACD", "EMA alignment", "VWAP deviation", "Bollinger position",
        "ADX", "Rate of change", "Support and resistance"),
    "Volatility": ("EWMA volatility", "Short realized volatility", "Medium realized volatility",
        "Long realized volatility", "ATR", "Volatility regime", "Jump detection", "Downside versus upside"),
    "Order book": ("Best imbalance", "Five-level imbalance", "Ten-level imbalance", "Order-flow imbalance",
        "Microprice deviation", "Spread changes", "Cancellation intensity", "Liquidity concentration"),
    "Trade flow": ("Cumulative volume delta", "Aggressive buy volume", "Aggressive sell volume",
        "Trade intensity", "Relative volume", "Largest trade", "Volume acceleration", "Pressure persistence"),
    "Cross-exchange": ("Coinbase momentum", "Kraken momentum", "OKX observations", "Price dispersion",
        "Trend agreement", "Lead-lag", "Perpetual funding", "Spot-futures basis"),
    "Market regime": ("Trending", "Mean reversion", "Consolidation", "Volatility expansion",
        "Volatility contraction", "Kalman trend", "Historical pattern similarity", "Trend reversal probability"),
}
HORIZONS = (1, 5, 15, 30, 60, 180, 300)


def factor_snapshot(terms, ticks, quote, estimate, now):
    """Return measured, versioned inputs. Absent keys represent unavailable factors."""
    values = {}
    at = now.timestamp()

    def record(name, value, source, age, role="Candidate"):
        if value is not None and math.isfinite(value):
            values[name] = {"value": float(value), "source": source, "age_seconds": age, "role": role}

    visual = {}
    record("Time remaining", (terms.closes - now).total_seconds(), "Kalshi contract clock", 0., "Gaussian input")
    source_ms = estimate.get("source_ms")
    if source_ms is not None and 0 <= at - source_ms / 1000 <= 3:
        age = at - source_ms / 1000
        simulation = estimate.get("simulation") or {}
        count = estimate["observed_count"]
        strike = float(terms.target)
        sigma = estimate["sigma_dollars_per_sqrt_second"]
        p = estimate["probability_yes"]
        # Derivative per dollar of current index under the conditional Gaussian,
        # holding the observed settlement sum and volatility fixed.
        z = (estimate["mean"] - (strike - .5 * 10 ** -terms.precision)) / estimate["sd"]
        sensitivity = math.exp(-.5 * z ** 2) / math.sqrt(2 * math.pi) * estimate["remaining"] / (60 * estimate["sd"])
        for name, value, role in (
            ("Distance to target", estimate["reference_price"] - strike, "Gaussian input"),
            ("Gaussian probability", p, "Displayed model"),
            ("Student-t probability", simulation.get("probability_yes"), "Separate simulation"),
            ("Gaussian Monte Carlo probability", simulation.get("gaussian_probability_yes"), "Separate simulation"),
            ("Partial settlement average", estimate["observed_sum"] / count if count else None, "Gaussian input"),
            ("Required remaining average", estimate["required_average"], "Model diagnostic"),
            ("Probability sensitivity", sensitivity, "Model diagnostic"),
            ("EWMA volatility", sigma, "Gaussian input"),
        ):
            record(name, value, "CF Benchmarks and official contract", age, role)
        history = sorted({tick["source_ms"]: float(tick["price"]) for tick in ticks
                          if source_ms - 302000 <= tick["source_ms"] <= source_ms
                          and tick["source_ms"] / 1000 <= tick["received"] <= at
                          and math.isfinite(float(tick["price"])) and float(tick["price"]) > 0}.items())
        moments = np.asarray([stamp for stamp, _ in history], dtype=float) / 1000
        prices = np.asarray([price for _, price in history])
        if len(prices) >= 2:
            reference_factors(record, moments, prices, age, visual)
    book = quote.get("research_book") or {}
    if (quote.get("status") == "Live" and (quote.get("contract") or {}).get("ticker") == terms.ticker
            and book and at - 3 <= book["source"] <= book["received"] <= at):
        age = at - book["source"]
        mid, weighted = book.get("mid"), book.get("weighted_mid")
        for name, value in (
            ("Best imbalance", book.get("imbalance")), ("Five-level imbalance", book.get("imbalance_5")),
            ("Ten-level imbalance", book.get("imbalance_10")),
            ("Liquidity concentration", book.get("top_depth_share")),
            ("Microprice deviation", weighted - mid if weighted is not None and mid is not None else None),
        ):
            record(name, value, "Kalshi order book", age)
        flow_at = book.get("flow_as_of")
        if flow_at is not None and at - 3 <= flow_at <= at:
            for name, field in (("Order-flow imbalance", "observed_ofi_5s"),
                                ("Cumulative volume delta", "signed_trade_volume_5s"),
                                ("Aggressive buy volume", "buy_volume_5s"),
                                ("Aggressive sell volume", "sell_volume_5s"),
                                ("Trade intensity", "trade_intensity_5s"),
                                ("Largest trade", "largest_observed_trade_5s")):
                is_book = name == "Order-flow imbalance"
                event_age = book.get("ofi_age" if is_book else "trade_age")
                if event_age is not None:
                    record(name, book.get(field), "Kalshi book events" if is_book else "Kalshi executed trades",
                           at - flow_at + event_age)
    return {"version": REGISTRY_VERSION, "measured": values, "visual": visual}


def reference_factors(record, stamps, prices, age, visual=None):
    source = "CF Benchmarks 1 Hz"
    returns = {}
    for horizon, name in zip(HORIZONS, GROUPS["Momentum"]):
        target = stamps[-1] - horizon
        i = np.searchsorted(stamps, target, side="right") - 1
        if i >= 0 and target - stamps[i] <= 1:
            returns[horizon] = math.log(prices[-1] / prices[i])
            record(name, returns[horizon], source, age)
    if 5 in returns and 15 in returns:
        record("Price acceleration", returns[5] / 5 - (returns[15] - returns[5]) / 10, source, age)
    if 30 in returns:
        record("Rate of change", math.expm1(returns[30]), source, age)
    gap = np.flatnonzero(np.diff(stamps) > 3)
    if gap.size:
        i = gap[-1] + 1
        prices, stamps = prices[i:], stamps[i:]
    squared = np.diff(np.log(prices)) ** 2
    volatilities = {}
    for seconds, name in zip((15, 60, 300), GROUPS["Volatility"][1:4]):
        i = np.searchsorted(stamps, stamps[-1] - seconds, side="right") - 1
        if i >= 0:
            volatility = math.sqrt(float(squared[i:].sum()) / (stamps[-1] - stamps[i]))
            volatilities[seconds] = volatility
            record(name, volatility, source, age)
    if 15 in volatilities and volatilities.get(60, 0) > 0:
        ratio = volatilities[15] / volatilities[60]
        record("Volatility regime", ratio, source, age)
        record("Volatility expansion", max(0, ratio - 1), source, age)
        record("Volatility contraction", max(0, 1 - ratio), source, age)
    if len(prices) >= 20 and np.allclose(np.diff(stamps[-20:]), 1, atol=.15):
        recent = prices[-20:]
        deviation = float(recent.std())
        if deviation > 0:
            record("Bollinger position", .5 + (recent[-1] - recent.mean()) / (4 * deviation), source, age)


    if len(prices) >= 15 and np.allclose(np.diff(stamps[-15:]), 1, atol=.15):
        changes = np.diff(prices[-15:])
        gains = float(np.maximum(changes, 0).sum())
        losses = float(np.maximum(-changes, 0).sum())
        if gains + losses > 0:
            record("RSI", 100 * gains / (gains + losses), source, age)
    if len(prices) >= 78 and np.allclose(np.diff(stamps[-78:]), 1, atol=.15):
        def ema(period):
            level = prices[-78]
            alpha = 2 / (period + 1)
            for price in prices[-77:]:
                level += alpha * (price - level)
            return float(level)

        fast, slow = ema(12), ema(26)
        if visual is not None:
            visual.update(ema12=fast, ema26=slow)
        record("MACD", fast - slow, source, age)
        record("EMA alignment", (fast - slow) / prices[-1], source, age)
    if len(prices) >= 60 and np.allclose(np.diff(stamps[-60:]), 1, atol=.15):
        recent = prices[-60:]
        width = float(np.ptp(recent))
        if width > 0:
            record("Support and resistance", (recent[-1] - recent.min()) / width, source, age)
