"""Adapter for Atlas Terms and BenchmarkStream.view() as inspected 2026-12-08.
Returns an explicitly unvalidated shadow estimate, or a reason for abstention.
Does not change the existing production model, archive or Discord.
"""
from dataclasses import asdict
import math
from oracle_quant_math import gaussian, ewma_dollar_vol, monte_carlo

def shadow_forecast(terms,ticks,now,simulate=False):
    try:
        now_s=now.timestamp()
        if not terms.opened<=now<terms.closes or not ticks:
            raise ValueError("no active verified contract or index")
        close=terms.closes.timestamp()
        if close != int(close) or close%900:
            raise ValueError("unsupported close boundary")
        # Require source and arrival availability, exact 1-second grid for this
        # conservative adapter, and no stale last tick.
        valid=[t for t in ticks if t["source_ms"]/1000<=now_s and t["received"]<=now_s]
        if not valid:
            raise ValueError("no available index observations")
        last=valid[-1]; source=last["source_ms"]/1000
        if not 0<=now_s-source<=2 or source!=int(source):
            raise ValueError("stale or nonaligned source timestamp")
        seconds=int(close-source)
        if not 1<=seconds<=900:
            raise ValueError("outside modeled horizon")
        history=valid[-61:]
        if len(history)<61 or any(b["source_ms"]-a["source_ms"]!=1000 for a,b in zip(history,history[1:])):
            raise ValueError("need 61 contiguous one-second index ticks")
        sigma=ewma_dollar_vol([float(t["price"]) for t in history])
        observed=max(0,60-seconds); total=0.
        if observed:
            window=last.get("window")
            if not isinstance(window,dict):
                raise ValueError("official partial window missing")
            if (window["window_size"]!=observed or
                window["window_start_ts_ms"]!=int((close-60)*1000) or
                window["window_end_ts_exclusive"]!=last["source_ms"]):
                raise ValueError("official partial window boundary/count mismatch")
            total=float(window["value"])*observed
        est=gaussian(float(last["price"]),float(terms.target),seconds,
                     observed,total,sigma,terms.precision)
        simulation = monte_carlo(float(last["price"]), float(terms.target), seconds, observed, total,
                                 sigma, terms.precision, paths=1024, df=5) if simulate else None
        return {"status":"research_only_unvalidated","ticker":terms.ticker,
                "as_of":now.isoformat(),"source_ms":last["source_ms"],
                "sigma_dollars_per_sqrt_second":sigma,"simulation":simulation,**asdict(est)}
    except (AttributeError,KeyError,TypeError,ValueError,OverflowError,ZeroDivisionError) as exc:
        return {"status":"unavailable","reason":str(exc)}


LIVE_VERSION = "atlas-cf-live-math-v1"


def settlement_call(probability):
    if probability is None:
        return "INSUFFICIENT EVIDENCE"
    displayed = round(100 * probability, 1)
    return "YES" if displayed >= 55 else "NO" if displayed <= 45 else "NEUTRAL"


def live_forecast(terms, ticks, now, simulate=True):
    """Use fresh authorized 1 Hz observations, preserving actual elapsed time."""
    import numpy as np

    from oracle_quant_math import timed_settlement

    def unavailable(reason):
        return {"status": "unavailable", "reason": reason}

    if terms is None or not terms.opened <= now < terms.closes:
        return unavailable("Waiting for an active contract with verified official terms.")
    at = now.timestamp()
    close = terms.closes.timestamp()
    try:
        visible = sorted((item for item in ticks if
                          at - 90 <= item["source_ms"] / 1000 <= item["received"] <= at),
                         key=lambda item: item["source_ms"])
        if not visible or at - visible[-1]["source_ms"] / 1000 > 3:
            return unavailable("Waiting for a fresh authorized CF Benchmarks 1 Hz observation.")
        last = visible[-1]
        stamps = np.asarray([item["source_ms"] / 1000 for item in visible])
        if len(stamps) < 30 or stamps[-1] - stamps[0] < 28:
            return {**unavailable(f"Volatility warming up: {len(stamps)} of at least 30 reference ticks."),
                    "warmup_ticks": len(stamps)}
        elapsed = np.diff(stamps)
        if np.any(elapsed <= 0) or np.any(elapsed > 3):
            # Keep the most recent uninterrupted segment after an exchange gap.
            bad = np.flatnonzero((elapsed <= 0) | (elapsed > 3))
            visible = visible[int(bad[-1]) + 1:]
            stamps = stamps[int(bad[-1]) + 1:]
            if len(stamps) < 30 or stamps[-1] - stamps[0] < 28:
                return {**unavailable("Reference sequence has a gap. Waiting for 30 recent ticks to measure volatility."),
                        "warmup_ticks": len(stamps)}
            elapsed = np.diff(stamps)
        prices = np.asarray([item["price"] for item in visible], dtype=float)
        if not np.isfinite(prices).all() or np.any(prices <= 0):
            return unavailable("Reference tick prices are invalid.")
        increments = np.diff(prices) ** 2 / elapsed
        variance = float(increments[0])
        for squared, dt in zip(increments[1:], elapsed[1:]):
            decay = 2 ** (-float(dt) / 30.)
            variance = decay * variance + (1 - decay) * float(squared)
        if not math.isfinite(variance) or variance <= 0:
            return unavailable("Reference volatility is zero or unavailable.")
        source = float(stamps[-1])
        observed_count, observed_sum = 0, 0.
        # The settlement sample grid consists of the 60 seconds ending at close.
        if source >= close - 59 or at >= close - 59:
            window = last.get("window")
            if not isinstance(window, dict):
                return unavailable("Waiting for the official partial settlement window.")
            count, start, end = (window.get("window_size"), window.get("window_start_ts_ms"),
                                 window.get("window_end_ts_exclusive"))
            if (type(count) is not int or not 1 <= count < 60
                    or type(start) is not int or type(end) is not int
                    or start != int((close - 60) * 1000)
                    or not last["source_ms"] - 1000 <= end <= int(close * 1000) + 1
                    or abs((close - 60 + count) - source) >= 1
                    or close - (59 - count) <= source):
                return unavailable("Official partial settlement count or quarter-hour boundary does not match.")
            observed_count = count
            observed_sum = float(window["value"]) * count
        times = np.arange(close - (59 - observed_count), close + .5) - source
        est, simulation = timed_settlement(float(prices[-1]), float(terms.target), math.sqrt(variance),
                                           terms.precision, times, observed_sum, simulate=simulate)
        return {**asdict(est), "status": "research_only_unvalidated", "model": LIVE_VERSION,
                "source_ms": last["source_ms"], "received": last["received"], "reference_price": float(prices[-1]),
                "as_of": now.isoformat(),
                "observed_count": observed_count, "observed_sum": observed_sum,
                "reference_momentum": float(math.log(prices[-1] / prices[0])),
                "sigma_dollars_per_sqrt_second": math.sqrt(variance), "simulation": simulation}
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        return unavailable(f"Reference inputs failed validation: {exc}")
