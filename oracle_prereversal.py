"""Continuous pre-reversal scores from existing Leviathan, microflow and spot feeds."""

from math import isfinite

from oracle_bocpd import VERSION as BOCPD_VERSION
from oracle_leviathan import VERSION as LEVIATHAN_VERSION
from oracle_microflow import VERSION as MICROFLOW_VERSION

VERSION = "oracle-prereversal-v1"
EARLY_CENTERED = .18
EARLY_SCORE = .62


def _finite(value):
    return value is not None and isfinite(value)


def _clip(value, low=-1., high=1.):
    return max(low, min(high, float(value)))


def _fresh(snapshot, now, source_key="source", limit=3.):
    source = None if not snapshot else snapshot.get(source_key)
    return source is not None and 0 <= now - source <= limit


def absorption_score(view):
    """Signed absorption: positive supports YES, negative supports NO."""
    if not view:
        return None
    relative, change = view.get("relative_5s"), view.get("price_change_5s")
    pressure = ((view.get("windows") or {}).get("5") or {}).get("imbalance")
    if not all(_finite(value) for value in (relative, pressure, change)):
        label = view.get("absorption")
        if label == "Possible seller absorption":
            return -.7
        if label == "Possible buyer absorption":
            return .7
        return None
    intensity = _clip((relative - 1.) / 2., 0., 1.)
    opposed = 1. if change * pressure <= 0 else 0.
    magnitude = intensity * min(1., abs(pressure) / .6) * opposed
    if magnitude <= 0:
        return 0.
    # Aggressive buying that fails to lift price is seller absorption (bearish).
    return _clip(-magnitude if pressure > 0 else magnitude)


def exhaustion_score(view):
    """Signed exhaustion: buying exhaustion is bearish, selling exhaustion is bullish."""
    if not view:
        return None
    label = view.get("exhaustion")
    if label == "Possible buying exhaustion":
        return -.75
    if label == "Possible selling exhaustion":
        return .75
    relative, change = view.get("relative_5s"), view.get("price_change_5s")
    pressure = ((view.get("windows") or {}).get("5") or {}).get("imbalance")
    if not all(_finite(value) for value in (relative, pressure, change)):
        return 0. if view.get("version") == LEVIATHAN_VERSION else None
    fade = _clip(1. - relative, 0., 1.)
    stalled = 1. if abs(change) < .0004 else _clip(1. - abs(change) / .002, 0., 1.)
    direction = -1. if pressure > .2 else 1. if pressure < -.2 else 0.
    return _clip(direction * fade * stalled * min(1., abs(pressure)))


def microflow_score(snapshot, now):
    """Signed micro-candle score from exhaustion, wick rejection and trap structure."""
    if not snapshot or snapshot.get("version") != MICROFLOW_VERSION or not _fresh(snapshot, now):
        return None
    features = snapshot.get("features") or {}
    score = 0.
    streak = features.get("streak") or 0
    if features.get("exhaustion") and streak:
        score += -.55 if streak > 0 else .55
    wick = features.get("wick")
    if wick == "Upper-wick rejection":
        score -= .35
    elif wick == "Lower-wick rejection":
        score += .35
    structure = features.get("structure")
    if structure == "Possible bull trap":
        score -= .4
    elif structure == "Possible bear trap":
        score += .4
    acceleration = features.get("body_acceleration")
    if _finite(acceleration):
        score += _clip(-acceleration * 8., -.2, .2)
    return _clip(score)


def cvd_divergence_score(price_return, signed_volume):
    if not _finite(price_return) or not _finite(signed_volume) or price_return == 0 or signed_volume == 0:
        return 0.
    if price_return * signed_volume >= 0:
        return 0.
    return _clip(-1. if price_return > 0 else 1.)


def spot_cvd_score(spot, now):
    scores = []
    for view in (spot or {}).values():
        if not view or not _fresh(view, now):
            continue
        change = view.get("price_change_5s")
        delta = ((view.get("windows") or {}).get("5") or {}).get("delta")
        value = cvd_divergence_score(change, delta)
        if value:
            scores.append(value)
        absorption = absorption_score(view)
        exhaustion = exhaustion_score(view)
        if absorption:
            scores.append(absorption)
        if exhaustion:
            scores.append(exhaustion)
    if not scores:
        return None
    return _clip(sum(scores) / len(scores))


def signed_pressure(estimate, now):
    """Combine available signed pre-reversal evidence. Positive supports YES."""
    parts = []
    leviathan = estimate.get("leviathan") or {}
    if leviathan.get("version") == LEVIATHAN_VERSION and _fresh(leviathan, now):
        for value in (absorption_score(leviathan), exhaustion_score(leviathan)):
            if value is not None:
                parts.append(value)
        change = leviathan.get("price_change_5s")
        delta = ((leviathan.get("windows") or {}).get("5") or {}).get("delta")
        divergence = cvd_divergence_score(change, delta)
        if divergence:
            parts.append(divergence)
    micro = microflow_score(estimate.get("microflow"), now)
    if micro is not None:
        parts.append(micro)
    spot = spot_cvd_score(estimate.get("spot"), now)
    if spot is not None:
        parts.append(spot)
    factors = (estimate.get("factors") or {}).get("measured") or {}
    jump = (factors.get("Jump detection") or {}).get("value")
    lead = (factors.get("Lead-lag") or {}).get("value")
    coinbase = (factors.get("Coinbase momentum") or {}).get("value")
    if _finite(coinbase):
        parts.append(_clip(coinbase * 80.))
    if _finite(lead) and _finite(coinbase):
        parts.append(_clip(coinbase * 40. * (1. if lead >= 0 else .4)))
    bocpd = estimate.get("bocpd") or {}
    shift = bocpd.get("score") if bocpd.get("version") == BOCPD_VERSION else None
    if not parts and not _finite(shift) and not _finite(jump):
        return None
    signed = sum(parts) / len(parts) if parts else 0.
    return {"signed": _clip(signed), "components": len(parts),
            "jump": float(jump) if _finite(jump) else None,
            "bocpd": float(shift) if _finite(shift) else 0.}


def pre_reversal_features(estimate, origin, now):
    """Bounded warning features aligned against the currently dominant forecast side."""
    pressure = signed_pressure(estimate, now)
    if pressure is None or origin not in ("YES", "NO"):
        return {"version": VERSION, "score": 0., "signed": 0., "target_side": None,
                "early_warning": False, "components": 0}
    sign = 1. if origin == "YES" else -1.
    against = _clip(-sign * pressure["signed"], 0., 1.)
    shift = pressure["bocpd"]
    jump = pressure["jump"] or 0.
    score = _clip(against + .25 * shift + .15 * max(0., jump), 0., 1.)
    target = "NO" if origin == "YES" else "YES"
    return {"version": VERSION, "score": float(score), "signed": float(pressure["signed"]),
            "target_side": target if score >= .35 else None,
            "early_warning": bool(score >= EARLY_SCORE),
            "components": pressure["components"], "bocpd": shift, "jump": pressure["jump"]}


def attach_spot(quote, asset, now, streams=None):
    """Attach fresh Coinbase/Kraken trade views when authorized streams exist."""
    streams = streams or {}
    spot = dict(quote.get("spot") or {})
    for name, stream in streams.items():
        if stream is None:
            continue
        try:
            view = stream.volume_view(asset, now)
        except (AttributeError, KeyError, TypeError, ValueError):
            view = None
        if view:
            path = None
            try:
                path = stream.price_path(asset, now)
            except (AttributeError, KeyError, TypeError, ValueError):
                path = None
            spot[name] = {**view, "prices": path} if path else view
    if spot:
        quote["spot"] = spot
    return quote
