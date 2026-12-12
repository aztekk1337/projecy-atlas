"""Coordinate Atlas intelligence without changing existing live probabilities."""

from dataclasses import asdict, dataclass, field
import math

from oracle_adaptive_path import path_diagnostics
from oracle_leviathan import checkpoint_snapshot
from oracle_microflow import shock_events
from oracle_quant_adapter import LIVE_VERSION
from oracle_prime import quote_divergence

VERSION = "oracle-apex-v1"


@dataclass(frozen=True)
class Evidence:
    layer: str
    quality: str
    version: str
    horizon_seconds: float
    source: str | None = None
    source_at: float | None = None
    age_seconds: float | None = None
    observations: dict = field(default_factory=dict)
    implication: str | None = None
    probability_yes: float | None = None
    uncertainty: dict | None = None
    validation: str = "No Apex validation"


def collect(terms, estimate, quote, now, reversal=None):
    """Summarize already observed inputs. Missing layers never add model weight."""
    at = now.timestamp()
    horizon = max(0., (terms.closes - now).total_seconds())
    tick = estimate.get("source_ms")
    source = tick / 1000 if tick is not None else None
    received = estimate.get("received")
    p = estimate.get("probability_yes")
    fresh = (source is not None and received is not None and at - 3 <= source <= received <= at
             and p is not None and math.isfinite(p) and 0 <= p <= 1)
    baseline = p if fresh else None
    factors = (estimate.get("factors") or {}).get("measured", {}) if fresh else {}
    prime = (estimate.get("prime") or {}) if fresh else {}
    structures = prime.get("structure") or {}
    metrics = {name: item["value"] for name, item in factors.items()
               if name in {"5-second return", "30-second return", "3-minute return",
                           "Volatility regime", "Price acceleration", "EWMA volatility"}}
    sim = estimate.get("simulation") if fresh else None
    tape = checkpoint_snapshot(quote, at, terms.ticker)
    evidence = {}
    def add(name, quality, observations=None, stamp=None, provider=None, implication=None,
            probability=None, uncertainty=None, version=VERSION, validation="No Apex validation"):
        evidence[name] = asdict(Evidence(
            name, quality, version, horizon, provider, stamp, at - stamp if stamp is not None else None,
            observations or {}, implication, probability, uncertainty, validation,
        ))

    if fresh:
        interval = {"settlement_low_90": estimate.get("low_90"), "settlement_high_90": estimate.get("high_90")}
        add("Quant", "Fresh", {"target": float(terms.target), "reference": estimate.get("reference_price"),
                              "sigma": estimate.get("sigma_dollars_per_sqrt_second")},
            source, terms.index, probability=baseline, uncertainty=interval,
            version=estimate.get("model", LIVE_VERSION), validation="Existing experimental benchmark")
        add("Chronos", "Observed", {"partial_count": estimate.get("observed_count"),
                                    "required_remaining_average": estimate.get("required_average")},
            source, terms.index)
        add("Sentinel", "Observed", {"model_disagreement": prime.get("model_disagreement"),
                                     "measured_factor_count": len(factors)}, source, terms.index)
        add("Prime", "Observed" if prime else "Unavailable", metrics if prime else None,
            source if prime else None, terms.index if prime else None,
            version=prime.get("version", VERSION))
        if structures:
            bar_age = structures.get("5", {}).get("age_seconds")
            chart_stamp = at - bar_age if bar_age is not None else None
            add("Vision", "Observed", structures, chart_stamp, terms.index)
            patterns = [item["event"] for item in structures.values()
                        if item["event"] in {"Upside breakout rejected", "Downside breakout rejected",
                                             "Both range boundaries tested"}]
            add("Ghost", "Observed", {"rejected_breakouts": patterns}, chart_stamp, terms.index)
        try:
            path = path_diagnostics(terms, estimate)
        except (ArithmeticError, KeyError, TypeError, ValueError):
            path = None
        if path:
            add("Cortex", "Shadow", path, source, terms.index, version=path["version"])
        if sim:
            add("Phantom", "Shadow", {"gaussian_mc_yes": sim.get("gaussian_probability_yes"),
                                      "draws": sim.get("paths")}, source, terms.index,
                probability=sim.get("probability_yes"),
                uncertainty={"mc_sampling_interval": sim.get("simulation_probability_interval")})
        if reversal and reversal.get("probability_yes") is not None:
            add("Reversal", "Observed", {"state": reversal["state"], "velocity": reversal.get("velocity")},
                reversal.get("stamp"), terms.index)

    market = quote_divergence(terms, quote, baseline, at) or {}
    market_source = (quote.get("event") or {}).get("source")
    if market and market_source is not None and at - 3 <= market_source <= at:
        add("Market comparison", "Fresh", market, market_source, "Kalshi",
            probability=market.get("midpoint"), validation="Market benchmark")
    if tape:
        pressure = tape.get("pressure")
        implication = "YES-side flow" if pressure is not None and pressure > 0 else (
            "NO-side flow" if pressure is not None and pressure < 0 else None)
        add("Leviathan", "Observed", tape, tape["source"], "Kalshi executions", implication,
            version=tape["version"])
        if baseline is not None and pressure is not None:
            opposite = (baseline - .5) * pressure < 0
            add("Paradox", "Observed", {"flow_opposes_gaussian": opposite}, tape["source"],
                "Kalshi executions and CF Benchmarks",
                "Opposing evidence" if opposite else "No opposing pressure in this comparison")
    micro = quote.get("microflow") or {}
    micro_at = micro.get("source")
    if micro_at is not None and 0 <= at - micro_at <= 3 and micro.get("features"):
        add("Micro-Flow", "Shadow", micro["features"], micro_at, "Kalshi executions",
            version=micro["version"])
    warnings = shock_events(quote, micro, at)
    if warnings and tape:
        add("Market Shock Radar", "Shadow", {"warnings": warnings}, tape["source"], "Kalshi executions")
    gaps = {
        "Quant": "Fresh official settlement inputs required", "Prime": "No eligible Prime observation",
        "Vision": "Contiguous completed index bars required", "Cortex": "No eligible path diagnostics",
        "Leviathan": "No fresh authorized execution flow", "Reversal": "No continuous Radar reading",
        "Hydra": "Authorized liquidation and derivatives feed required",
        "Ghost": "No eligible chart structure", "Domino": "Timestamp-aligned cross-asset history required",
        "Velocity": "Entitled aligned multi-exchange history required", "Echo": "Cortex Recall is on demand",
        "Catalyst": "Verified point-in-time economic calendar required", "Nemesis": "Offline matched-error report",
        "Paradox": "Both settlement estimate and fresh measured flow required",
        "Phantom": "No eligible simulation", "Chronos": "Verified partial settlement observations required",
        "Micro-Flow": "No contiguous fresh executed candle measurements",
        "Market Shock Radar": "No corroborating measurements or rule-based warning",
        "Sentinel": "No eligible reference evidence", "Evolution": "Offline evaluation and promotion review",
    }
    for name, reason in gaps.items():
        if name not in evidence:
            add(name, "Unavailable", {"reason": reason})
    return {"version": VERSION, "as_of": now.isoformat(), "horizon_seconds": horizon, "layers": evidence,
            "independent_yes": baseline, "independent_no": 1 - baseline if baseline is not None else None,
            "market_informed_yes": None, "market_midpoint": market.get("midpoint"),
            "contributors": ["Quant"] if baseline is not None else [],
            "decision": "Existing independent Gaussian" if fresh else "Insufficient evidence"}
