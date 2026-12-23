"""On-demand native view of the existing independent Oracle research modules."""
import math
from numbers import Integral, Real
from threading import Lock

from oracle_apex import collect
from oracle_factors import factor_snapshot
from oracle_prime import attach_prime
from oracle_quant_adapter import live_forecast

def clean(value, depth=0):
    if depth > 8:
        return None
    if value is None or type(value) is bool:
        return value
    if isinstance(value, str):
        return value[:350]
    if isinstance(value, Integral):
        return int(value)
    if isinstance(value, Real):
        result = float(value)
        return result if math.isfinite(result) else None
    if isinstance(value, dict):
        return {str(k)[:100]:clean(v, depth+1) for k,v in list(value.items())[:90]}
    if isinstance(value, (list, tuple)):
        return [clean(v, depth+1) for v in value[:120]]
    return None

def render(terms, ticks, quote, sampled, reversal, transport):
    # These are the same functions used in Streamlit's advanced diagnostics.
    # Monte Carlo is a comparison, never a replacement or input to Gaussian.
    research = live_forecast(terms, ticks, sampled, simulate=True)
    if research.get("probability_yes") is None:
        return None
    research["factors"] = factor_snapshot(terms, ticks, quote, research, sampled)
    attach_prime(terms, ticks, quote, research, sampled)
    apex = collect(terms, research, quote, sampled, reversal if transport == "websocket" else None)
    source = research["source_ms"]
    return clean({
        "schema": 1, "mode": "research_only", "asset": terms.asset, "ticker": terms.ticker,
        "source_ms":source, "observed_at_ms":int(sampled.timestamp()*1000), "forecast_weight": 0,
        "diagnostics": {
            "factors":research["factors"], "prime":research.get("prime"), "apex":apex,
            "simulation":research.get("simulation"),
            "feed":{"window_observations":research.get("observed_count"),
                    "required_remaining_average":research.get("required_average"),
                    "sigma_dollars_per_sqrt_second":research.get("sigma_dollars_per_sqrt_second"),
                    "settlement_low_90":research.get("low_90"), "settlement_high_90":research.get("high_90"),
                    "reference":terms.index,"transport":transport,
                    "receipt_lag_ms":(research["received"]-source/1000)*1000},
        },
        "confirmed_call":{"status":"unavailable","reason":"Authoritative confirmed-call journal is not connected."},
    })

class Diagnostics:
    def __init__(self, sampler_view, now):
        self.sampler_view, self.now = sampler_view, now
        self.lock = Lock()
        self.cache = {}

    def get(self, asset):
        unavailable = (503, {"error":"Waiting for fresh official forecast input for diagnostics."})
        context = self.sampler_view(asset)
        if not context:
            return unavailable
        terms, source, *inputs = context
        now = self.now()
        if not 0 <= now*1000-source < 3000 or now >= terms.closes.timestamp():
            return unavailable
        if not self.lock.acquire(blocking=False):
            return 503, {"error":"Oracle diagnostics are already refreshing."}
        try:
            key = terms.ticker, source
            previous, result = self.cache.get(asset, (None,None))
            if previous != key:
                result = render(terms,*inputs)
                self.cache[asset] = key, result
        except (AttributeError, ArithmeticError, KeyError, TypeError, ValueError):
            return 503, {"error":"Oracle diagnostics could not be calculated from the current input."}
        finally:
            self.lock.release()
        now = self.now()
        if (not result or result["source_ms"] != source or not 0 <= now*1000-source < 3000
                or now >= terms.closes.timestamp()):
            return unavailable
        return 200, {**result,"valid_for_ms":int(3000-(now*1000-source))}
