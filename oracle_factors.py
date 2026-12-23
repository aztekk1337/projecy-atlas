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
            jump_factors(record, moments, prices, age)
    spot_factors(record, ticks, quote, now, visual)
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


def jump_factors(record, stamps, prices, age):
    """Realized vs bipower variation; jump share is bounded in [0, 1]."""
    if len(prices) < 12:
        return
    source = "CF Benchmarks 1 Hz"
    log_returns = np.diff(np.log(prices))
    if log_returns.size < 8:
        return
    realized = float(np.sum(log_returns ** 2))
    bipower = float((math.pi / 2.) * np.sum(np.abs(log_returns[1:]) * np.abs(log_returns[:-1])))
    if realized > 0:
        jump = max(0., realized - bipower) / realized
        record("Jump detection", jump, source, age)
        upside = float(np.sum(np.maximum(log_returns, 0.) ** 2))
        downside = float(np.sum(np.minimum(log_returns, 0.) ** 2))
        if upside > 0:
            record("Downside versus upside", downside / upside, source, age)


def _bucket_prices(points, start, end):
    buckets = {}
    for stamp, price in points:
        if start <= stamp <= end and price > 0 and math.isfinite(price):
            buckets[int(stamp)] = float(price)
    return buckets


def _series_return(buckets, horizon, end):
    last = buckets.get(int(end))
    prior = None
    for lag in range(horizon, horizon + 3):
        prior = buckets.get(int(end) - lag)
        if prior:
            break
    if last and prior:
        return math.log(last / prior)
    return None


def spot_factors(record, ticks, quote, now, visual=None):
    """Measure Coinbase/Kraken lead-lag, dispersion and spot CVD when tapes are fresh."""
    at = now.timestamp()
    spot = quote.get("spot") or {}
    cf = sorted({tick["source_ms"] / 1000: float(tick["price"]) for tick in ticks
                 if tick.get("source_ms") is not None and tick.get("price")
                 and math.isfinite(float(tick["price"])) and float(tick["price"]) > 0
                 and tick["source_ms"] / 1000 <= tick.get("received", at) <= at
                 and at - 40 <= tick["source_ms"] / 1000 <= at}.items())
    cf_buckets = {int(stamp): price for stamp, price in cf}
    venues = {}
    for name, label in (("Coinbase", "Coinbase momentum"), ("Kraken", "Kraken momentum")):
        view = spot.get(name) or {}
        source = view.get("source")
        if source is None or not 0 <= at - source <= 3:
            continue
        age = at - source
        momentum = view.get("price_change_15s")
        if momentum is None:
            momentum = view.get("price_change_5s")
        if momentum is not None and math.isfinite(momentum):
            record(label, math.log1p(momentum) if momentum > -1 else None, name + " executed trades", age)
        path = view.get("prices") or []
        buckets = _bucket_prices(path, at - 30, at)
        if buckets:
            venues[name] = (view, buckets, age)
        last = view.get("last_price")
        if last:
            venues.setdefault(name, (view, buckets, age))
    prices = []
    momenta = []
    ages = []
    for name, (view, buckets, age) in venues.items():
        last = view.get("last_price") or (buckets[max(buckets)] if buckets else None)
        if last:
            prices.append(last)
            ages.append(age)
        change = view.get("price_change_5s")
        if change is not None and math.isfinite(change):
            momenta.append(change)
    if len(prices) >= 2:
        mean = sum(prices) / len(prices)
        if mean > 0:
            dispersion = math.sqrt(sum((price - mean) ** 2 for price in prices) / len(prices)) / mean
            record("Price dispersion", dispersion, "Coinbase and Kraken executed trades", max(ages) if ages else 0.)
    if len(momenta) >= 2:
        agree = sum(1 for left, right in zip(momenta, momenta[1:]) if left * right > 0)
        record("Trend agreement", agree / (len(momenta) - 1), "Coinbase and Kraken executed trades",
               max(ages) if ages else 0.)
    coinbase = venues.get("Coinbase")
    if coinbase and cf_buckets:
        _, buckets, age = coinbase
        lead = _lead_lag(buckets, cf_buckets, at)
        if lead is not None:
            record("Lead-lag", lead, "Coinbase vs CF Benchmarks", age)
    # Spot CVD divergence versus the official index path, using the freshest spot tape.
    index_return = None
    if len(cf) >= 2 and cf[-1][0] - cf[0][0] >= 4:
        index_return = math.log(cf[-1][1] / cf[0][1])
    signed = []
    for view, _, age in venues.values():
        delta = ((view.get("windows") or {}).get("15") or view.get("windows") or {}).get("delta")
        if delta is None:
            delta = ((view.get("windows") or {}).get("5") or {}).get("delta")
        if delta is not None and math.isfinite(delta):
            signed.append((delta, age))
    if index_return is not None and signed:
        delta = sum(value for value, _ in signed) / len(signed)
        divergence = 0. if index_return * delta >= 0 else math.copysign(
            min(1., abs(delta) / (abs(delta) + 1.)), -index_return)
        if visual is not None:
            visual["spot_cvd_divergence"] = float(divergence)
            visual["spot_cvd"] = float(delta)


def _lead_lag(leader, follower, end, max_lag=3):
    """Positive lag means the leader's return leads the follower."""
    best, best_corr = None, 0.
    seconds = [second for second in range(int(end) - 24, int(end) + 1)
               if second in leader and second in follower]
    if len(seconds) < 8:
        return None
    leader_r, follower_r = [], []
    for left, right in zip(seconds, seconds[1:]):
        if leader[left] > 0 and follower[left] > 0:
            leader_r.append(math.log(leader[right] / leader[left]) if right in leader and leader[left] else None)
            follower_r.append(math.log(follower[right] / follower[left]) if right in follower else None)
    paired = [(a, b) for a, b in zip(leader_r, follower_r) if a is not None and b is not None]
    if len(paired) < 6:
        return None
    a = np.asarray([row[0] for row in paired])
    b = np.asarray([row[1] for row in paired])
    for lag in range(-max_lag, max_lag + 1):
        if lag < 0:
            left, right = a[-lag:], b[:len(b) + lag]
        elif lag > 0:
            left, right = a[:len(a) - lag], b[lag:]
        else:
            left, right = a, b
        if len(left) < 5 or left.std() == 0 or right.std() == 0:
            continue
        corr = float(np.corrcoef(left, right)[0, 1])
        if math.isfinite(corr) and abs(corr) > abs(best_corr):
            best, best_corr = float(lag), corr
    return best
