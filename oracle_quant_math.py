"""Atlas V3 shadow models. No API calls, no trading, no production promotion."""
from dataclasses import dataclass
from decimal import Decimal
import math
import numpy as np

VERSION = "atlas-quant-shadow-v1"

@dataclass(frozen=True)
class Estimate:
    probability_yes: float
    mean: float
    sd: float
    low_90: float
    high_90: float
    remaining: int
    required_average: float
    model: str = VERSION

def _finite(x):
    return math.isfinite(float(x))

def _inputs(spot, strike, seconds, observed, observed_sum, sigma, precision, drift):
    if type(seconds) is not int or not 1 <= seconds <= 900:
        raise ValueError("seconds must be an aligned integer from 1 to 900")
    if type(observed) is not int or observed != max(0, 60-seconds):
        raise ValueError("incomplete or mismatched official settlement window")
    if not all(_finite(x) for x in (spot,strike,observed_sum,sigma,drift)):
        raise ValueError("nonfinite input")
    if spot <= 0 or strike <= 0 or sigma <= 0 or (observed == 0 and observed_sum != 0) or (observed and observed_sum <= 0):
        raise ValueError("invalid price, volatility or partial sum")
    if precision not in (2,4):
        raise ValueError("unsupported precision")
    d = Decimal(str(strike))
    quantum = Decimal(1).scaleb(-precision)
    if d != d.quantize(quantum):
        raise ValueError("strike not aligned with official precision")
    # For a continuous distribution, exact halfway ties have probability zero.
    threshold = float(d-quantum/2)
    times = np.arange(max(1,seconds-59), seconds+1, dtype=float)
    return times, threshold

def gaussian(spot, strike, seconds, observed=0, observed_sum=0.,
             sigma=1., precision=2, drift=0.):
    """Arithmetic Brownian increments, USD/sqrt(second). Research only.

    The 60 observations are assumed to lie on a verified one-second grid,
    with the close tick included. Observed sum must be for that exact window.
    The current spot is conditioned on at its actual source timestamp.
    """
    times, threshold = _inputs(spot,strike,seconds,observed,observed_sum,sigma,precision,drift)
    m = (observed_sum + len(times)*spot + drift*float(times.sum()))/60
    # Independent increments have a triangular exposure to future readings.
    n = len(times)
    a = int(times[0])
    variance = sigma*sigma*(a*n*n + sum(j*j for j in range(1,n)))/3600
    sd = math.sqrt(variance)
    p = .5*math.erfc((threshold-m)/(math.sqrt(2)*sd))
    return Estimate(p,m,sd,m-1.6448536269514722*sd,m+1.6448536269514722*sd,
                    n,(60*strike-observed_sum)/n)

def monte_carlo(spot,strike,seconds,observed=0,observed_sum=0.,sigma=1.,
                precision=2,drift=0.,paths=4096,seed=42,df=None,
                jump_rate=0., jump_sd=0.):
    """Independent Gaussian or variance-normalized Student-t increments."""
    times, threshold = _inputs(spot,strike,seconds,observed,observed_sum,sigma,precision,drift)
    if type(paths) is not int or not 100 <= paths <= 20000:
        raise ValueError("paths outside resource limit")
    if df is not None and (not _finite(df) or df <= 2):
        raise ValueError("Student-t requires df > 2")
    if (not all(map(_finite, (jump_rate, jump_sd))) or not 0 <= jump_rate <= 1 or jump_sd < 0
            or bool(jump_rate) != bool(jump_sd)):
        raise ValueError("invalid symmetric jump-diffusion inputs")
    rng=np.random.default_rng(seed)
    # Each increment contributes to all remaining readings.
    weights=np.clip(seconds-np.arange(1,seconds+1)+1,0,len(times))/60
    base=(observed_sum+len(times)*spot+drift*float(times.sum()))/60
    chunks=[]
    for offset in range(0,paths,256):
        size=(min(256,paths-offset),seconds)
        innovations=(rng.standard_normal(size) if df is None else
                     rng.standard_t(df,size)*math.sqrt((df-2)/df))
        increments = sigma * innovations
        if jump_rate:
            count = rng.poisson(jump_rate, size)
            increments += jump_sd * np.sqrt(count) * rng.standard_normal(size)
        chunks.append(base + np.sum(increments * weights, axis=1))
    values=np.concatenate(chunks)
    p=float(np.mean(values>=threshold))
    # Wilson interval measures simulation sampling error only, not model error.
    z=1.959963984540054
    center=(p+z*z/(2*paths))/(1+z*z/paths)
    radius=z*math.sqrt(p*(1-p)/paths+z*z/(4*paths*paths))/(1+z*z/paths)
    lo,hi=np.quantile(values,[.05,.95])
    return {"model":VERSION+("-jump-mc" if jump_rate else "-student-t" if df else "-gaussian-mc"),
            "probability_yes":p,"mean":float(values.mean()),"sd":float(values.std(ddof=1)),
            "low_90":float(lo),"high_90":float(hi),"paths":paths,
            "simulation_probability_interval":[max(0.,center-radius),min(1.,center+radius)]}

def ewma_dollar_vol(prices, half_life=30.):
    """Requires regularly spaced, consecutive one-second prices."""
    a=np.asarray(prices,dtype=float)
    if a.ndim!=1 or len(a)<31 or not np.all(np.isfinite(a)) or np.any(a<=0) or not _finite(half_life) or half_life<=0:
        raise ValueError("insufficient valid contiguous prices")
    r=np.diff(a)
    v=float(np.mean(r[:min(30,len(r))]**2))
    lam=2**(-1/half_life)
    for x in r[min(30,len(r)):]:
        v=lam*v+(1-lam)*float(x*x)
    if v<=0:
        raise ValueError("zero measured volatility; do not claim certainty")
    return math.sqrt(v)

def book_features(bid,ask,bid_size,ask_size):
    """Best-queue weighted midpoint, not the full fitted Stoikov microprice."""
    if not all(_finite(x) for x in (bid,ask,bid_size,ask_size)) or not 0<bid<=ask or min(bid_size,ask_size)<0 or bid_size+ask_size<=0:
        raise ValueError("invalid or crossed book")
    total=bid_size+ask_size
    return {"mid":(bid+ask)/2,"spread":ask-bid,
            "imbalance":(bid_size-ask_size)/total,
            "weighted_mid":(ask*bid_size+bid*ask_size)/total}

def order_flow(previous,current):
    """Cont et al. best-quote event OFI; arguments (bid,ask,bid_size,ask_size)."""
    book_features(*previous); book_features(*current)
    b,a,bq,aq=current; pb,pa,pbq,paq=previous
    return ((bq if b>=pb else 0)-(pbq if b<=pb else 0)
            -(aq if a<=pa else 0)+(paq if a>=pa else 0))

def kalshi_mid(yes_bid, no_bid):
    """Dollars in [0,1], both sides must be contemporaneous and noncrossed."""
    if not all(_finite(x) for x in (yes_bid,no_bid)) or not 0<=yes_bid<=1 or not 0<=no_bid<=1:
        raise ValueError("invalid quote")
    ask=1-no_bid
    if yes_bid>ask+1e-12:
        raise ValueError("crossed book")
    return (yes_bid+ask)/2, max(0.,ask-yes_bid)


def probability_sensitivity(spot, strike, seconds, observed=0, observed_sum=0.,
                            sigma=1., precision=2, drift=0.):
    """Analytic conditional derivative of YES probability with respect to spot."""
    _, threshold = _inputs(spot, strike, seconds, observed, observed_sum, sigma, precision, drift)
    estimate = gaussian(spot, strike, seconds, observed, observed_sum, sigma, precision, drift)
    standardized = (estimate.mean - threshold) / estimate.sd
    density = math.exp(-.5 * standardized ** 2) / math.sqrt(2 * math.pi)
    return density * estimate.remaining / (60 * estimate.sd)


def timed_settlement(spot, strike, sigma, precision, waiting, observed_sum,
                     simulate=True, paths=2048):
    """Conditional arithmetic Brownian research on the remaining official grid."""
    times = np.asarray(waiting, dtype=float)
    n = len(times)
    # Reuse the production research input validation for strike precision and partial sum.
    _, threshold = _inputs(spot, strike, n, 60 - n, observed_sum, sigma, precision, 0.)
    dt = np.diff(times, prepend=0.)
    if not np.isfinite(dt).all() or np.any(dt <= 0):
        raise ValueError("remaining official observations must have positive elapsed times")
    weights = sigma * np.sqrt(dt) * np.arange(n, 0, -1) / 60
    mean = (observed_sum + n * spot) / 60
    sd = float(np.linalg.norm(weights))
    p = .5 * math.erfc((threshold - mean) / (math.sqrt(2) * sd))
    gaussian_estimate = Estimate(p, mean, sd, mean - 1.6448536269514722 * sd,
                                 mean + 1.6448536269514722 * sd, n, (60 * strike - observed_sum) / n)
    if not simulate:
        return gaussian_estimate, None
    # Fixed random seed avoids UI noise when revisiting the same input.
    rng = np.random.default_rng(42)
    innovations = rng.standard_t(5, (paths, n)) * math.sqrt(3 / 5)
    values = mean + np.sum(innovations * weights, axis=1)
    wins = int(np.count_nonzero(values >= threshold))
    probability = wins / paths
    z = 1.959963984540054
    scale = 1 + z * z / paths
    center = (probability + z * z / (2 * paths)) / scale
    radius = z * math.sqrt(probability * (1 - probability) / paths + z * z / (4 * paths * paths)) / scale
    normal = mean + np.sum(rng.standard_normal((paths, n)) * weights, axis=1)
    return gaussian_estimate, {"probability_yes": probability, "paths": paths,
                               "gaussian_probability_yes": float(np.mean(normal >= threshold)),
                               "simulation_probability_interval": [max(0., center - radius), min(1., center + radius)]}
