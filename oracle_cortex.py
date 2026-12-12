"""Small Cortex shadow observations. Existing forecasts remain the source of truth."""

from oracle_adaptive_path import path_diagnostics
from oracle_cortex_research import ProbabilityTick, probability_motion


def observe(terms, estimate, radar, now):
    if terms is None or estimate.get("probability_yes") is None:
        return {"quality": "Insufficient fresh inputs"}
    out = path_diagnostics(terms, estimate)
    prime = estimate.get("prime") or {}
    disagreement = prime.get("model_disagreement")
    measured = (estimate.get("factors") or {}).get("measured", {})
    regime_value = measured.get("Volatility regime", {}).get("value")
    samples = [ProbabilityTick(terms.ticker, stamp, p, estimate["model"]) for stamp, p in list(radar.samples)[-65:]]
    motion = {str(window): value for window in (5, 15, 30)
              if (value := probability_motion(samples, now.timestamp(), window=window, max_gap=3.)) is not None}
    seconds = (terms.closes - now).total_seconds()
    micro = estimate.get("microflow") or {}
    fresh_micro = micro.get("source") is not None and 0 <= now.timestamp() - micro["source"] <= 3
    return {"microflow": micro.get("features") if fresh_micro else None, "quality": "Fresh official input", "path": out, "motion": motion, "disagreement": disagreement,
            "volatility_ratio": regime_value, "seconds_remaining": seconds,
            "phase": "Final seconds" if seconds <= 10 else "Official settlement window" if seconds <= 60
                     else "Late contract" if seconds <= 180 else "Mid-contract" if seconds <= 600
                     else "Opening contract"}


def phantom(terms, estimate, paths=256, seed=2718):
    """Compare hypothetical paths using the verified remaining settlement schedule."""
    import numpy as np

    count = estimate["observed_count"]
    seconds = terms.closes.timestamp() - estimate["source_ms"] / 1000
    if not 1 <= seconds <= 901 or not 0 <= count < 60 or not 32 <= paths <= 512:
        raise ValueError("Invalid hypothetical simulation dimensions")
    spot, strike = estimate["reference_price"], float(terms.target)
    sigma = estimate["sigma_dollars_per_sqrt_second"]
    threshold = strike - .5 * 10 ** -terms.precision
    remaining = 60 - count
    # Merge the subsecond final interval and all integer settlement observations
    # onto one increasing path grid so both statistics share simulated paths.
    settlements = seconds - np.arange(remaining - 1, -1, -1)
    if settlements[0] <= 0:
        raise ValueError("Settlement schedule overlaps an observed reference")
    times = np.unique(np.concatenate((np.arange(1, int(seconds) + 1), settlements)))
    dt = np.diff(times, prepend=0)
    offsets = np.searchsorted(times, settlements)
    rng = np.random.default_rng(seed)
    gaussian = rng.standard_normal((paths, len(times)))
    shocks = gaussian * sigma * np.sqrt(dt)
    drift = .25 * sigma * dt
    # The drift assumptions are deliberately explicit stress parameters,
    # independent of any forecast or fit to future observations.
    scenarios = {
        "Baseline random walk": shocks,
        "Trend continuation": shocks + np.sign(estimate.get("reference_momentum", 0.)) * drift,
        "Trend reversal": shocks - np.sign(estimate.get("reference_momentum", 0.)) * drift,
        "Sideways compression": .5 * shocks,
        "Volatility expansion": 2 * shocks,
        "Heavy tails": rng.standard_t(5, shocks.shape) * np.sqrt(3 / 5) * sigma * np.sqrt(dt),
    }
    jump = shocks.copy()
    jump[:, len(times) // 2] += rng.choice((-1, 1), paths) * 4 * sigma * np.sqrt(30)
    scenarios["Discrete jump stress"] = jump
    mean_reverting = np.empty_like(shocks)
    previous = np.zeros(paths)
    for index, step in enumerate(dt):
        previous = np.exp(-step / 30) * previous + shocks[:, index]
        mean_reverting[:, index] = previous
    results = {}
    levels = {name: np.cumsum(increments, axis=1) for name, increments in scenarios.items()}
    levels["Mean reversion toward current index"] = mean_reverting
    for name, changes in levels.items():
        values = spot + changes
        averages = (estimate["observed_sum"] + values[:, offsets].sum(axis=1)) / 60
        if spot == strike:
            touches = np.ones(paths, dtype=bool)
        elif spot < strike:
            touches = np.any(values >= strike, axis=1)
        else:
            touches = np.any(values <= strike, axis=1)
        low, median, high = np.quantile(averages, (.05, .5, .95))
        results[name] = {"settlement_yes": float(np.mean(averages >= threshold)), "grid_touch": float(np.mean(touches)),
                         "p05": float(low), "median": float(median), "p95": float(high), "paths": paths}
    return results
