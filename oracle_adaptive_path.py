"""Shadow path diagnostics. None of these calculations replaces the settlement forecast."""

import math
from statistics import NormalDist


def first_passage(distance, sigma_per_sqrt_second, seconds):
    """Driftless Brownian probability of touching a fixed level before the horizon."""
    if (not all(map(math.isfinite, (distance, sigma_per_sqrt_second, seconds)))
            or distance < 0 or sigma_per_sqrt_second <= 0 or seconds <= 0):
        raise ValueError("First-passage inputs are outside their domain")
    return math.erfc(distance / (sigma_per_sqrt_second * math.sqrt(2 * seconds)))


def path_diagnostics(terms, estimate):
    if estimate.get("probability_yes") is None:
        return None
    reference = estimate["reference_price"]
    strike = float(terms.target)
    sigma = estimate["sigma_dollars_per_sqrt_second"]
    mean, deviation = estimate["mean"], estimate["sd"]
    n = estimate["remaining"]
    threshold = strike - .5 * 10 ** -terms.precision
    distribution = NormalDist()

    def shift_for(probability):
        return (threshold + distribution.inv_cdf(probability) * deviation - mean) * 60 / n

    return {
        "version": "adaptive-path-v1",
        "distance_in_30s_sigma": (reference - strike) / (sigma * math.sqrt(30)),
        "shift_to_45_yes": shift_for(.45), "shift_to_55_yes": shift_for(.55),
        "touch_target_30s": first_passage(abs(reference - strike), sigma, 30),
    }
