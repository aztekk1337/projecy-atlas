"""Optional Coinbase experimental estimate, kept outside official forecasts."""

import math

from oracle_feed import MINUTE
from oracle_jsonl import utc_now
from oracle_quant_math import gaussian, monte_carlo

MODEL = "coinbase-contract-proxy-v1"


def proxy_forecast(terms, snapshot, now, simulate=False):
    seconds = math.ceil((terms.closes - now).total_seconds())
    if not terms.opened <= now < terms.closes or not 61 <= seconds <= 900:
        return None
    if snapshot is None or snapshot.error or snapshot.observed is None or snapshot.observed > now:
        return None
    closes = snapshot.candles.loc[snapshot.candles.index + MINUTE <= now].Close.tail(61)
    if len(closes) != 61 or not closes.index.to_series().diff().iloc[1:].eq(MINUTE).all():
        return None
    age = (now - (closes.index[-1] + MINUTE)).total_seconds()
    if not 0 <= age <= 90:
        return None
    # A minute-close model cannot reconstruct CF's official partial window.
    changes = closes.diff().dropna()
    sigma = float((changes.pow(2).ewm(halflife=15, adjust=False).mean().iloc[-1] / 60) ** .5)
    if not math.isfinite(sigma) or sigma <= 0:
        return None
    spot = float(closes.iloc[-1])
    # Use the real Coinbase observation time as the conditional anchor.
    horizon = math.ceil((terms.closes - (closes.index[-1] + MINUTE)).total_seconds())
    if not 61 <= horizon <= 900:
        return None
    args = {"spot": spot, "strike": float(terms.target), "seconds": horizon,
            "sigma": sigma, "precision": terms.precision}
    result = gaussian(**args)
    return {"model_version": MODEL, "probability_yes": result.probability_yes,
            "source": "Coinbase Exchange USD candle proxy", "coinbase_close": spot,
            "coinbase_observed_at": (closes.index[-1] + MINUTE).isoformat(),
            "lower": result.low_90, "upper": result.high_90,
            "simulation": monte_carlo(**args, paths=1024, df=5) if simulate else None}


def save_proxy(archive, terms, now, checkpoint, estimate):
    if not terms.opened <= now < terms.closes or utc_now() >= terms.closes:
        return
    key = f"{terms.ticker}:{checkpoint}m:{MODEL}"
    archive.experiments.put(key, {**terms.as_record(), **estimate, "id": key,
                                  "checkpoint": checkpoint, "as_of": now})
