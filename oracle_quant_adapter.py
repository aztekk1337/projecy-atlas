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
