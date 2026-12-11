"""Atlas Cortex additive research helpers; no production promotion or trading."""
from dataclasses import dataclass
from math import isfinite, sqrt
from decimal import Decimal
from statistics import median
from typing import Mapping, Sequence

VERSION = "cortex-shadow-v1"


def _finite(x):
    return isinstance(x, (float, int)) and not isinstance(x, bool) and isfinite(x)


def _prob(x):
    return _finite(x) and 0 <= x <= 1


@dataclass(frozen=True)
class ProbabilityTick:
    contract: str
    time: float
    probability: float
    model: str


def probability_motion(ticks: Sequence[ProbabilityTick], asof: float,
                       window: float = 15, max_gap: float = 2):
    """Causal velocity and acceleration in probability units per second.
    Uses three anchors around asof, asof-window, asof-2*window.
    Refuses duplicates, mixed contracts/models and gaps; never smooths stale data.
    """
    if not all(_finite(x) for x in (asof, window, max_gap)) or min(window, max_gap) <= 0:
        raise ValueError("invalid time parameters")
    if not ticks:
        return None
    if any(not _finite(t.time) or not _prob(t.probability) or t.time > asof for t in ticks):
        raise ValueError("invalid or future tick")
    if len({(t.contract, t.model) for t in ticks}) != 1:
        raise ValueError("mixed contract/model")
    times = [t.time for t in ticks]
    if any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError("duplicate or out-of-order ticks")
    anchors = []
    for target in (asof-2*window, asof-window, asof):
        candidates = [t for t in ticks if t.time <= target]
        if not candidates or target-candidates[-1].time > max_gap:
            return None
        anchors.append(candidates[-1])
    a, b, c = anchors
    if not a.time < b.time < c.time:
        return None
    relevant = [t.time for t in ticks if a.time <= t.time <= c.time]
    if any(y-x > max_gap for x,y in zip(relevant, relevant[1:])):
        return None
    previous = (b.probability-a.probability)/(b.time-a.time)
    current = (c.probability-b.probability)/(c.time-b.time)
    acceleration = (current-previous)/((c.time-a.time)/2)
    return {"velocity": current, "acceleration": acceleration, "last_tick": c.time}


def sustained_flip(ticks: Sequence[ProbabilityTick], start: float, horizon: float,
                   side: str, threshold: float = .55, persistence: float = 3,
                   max_gap: float = 2, expires: float | None = None):
    """Retrospective research label: opposite dominance sustained in horizon.
    True = event observed; False = complete window without event; None = censored.
    Expires must be supplied to prevent labels spanning a contract rollover.
    """
    if side not in ("YES","NO") or not all(_finite(x) for x in
            (start,horizon,threshold,persistence,max_gap)) or not (
                .5 < threshold < 1 and 0 < persistence <= horizon and max_gap > 0):
        raise ValueError("invalid label parameters")
    end = start+horizon
    if not _finite(expires) or end >= expires:
        return None
    if not ticks:
        return None
    if len({(t.contract,t.model) for t in ticks}) != 1:
        raise ValueError("mixed contract/model")
    if any(not _finite(t.time) or not _prob(t.probability) for t in ticks):
        raise ValueError("invalid ticks")
    if any(b.time <= a.time for a,b in zip(ticks,ticks[1:])):
        raise ValueError("duplicate or out-of-order ticks")
    rows = [t for t in ticks if start <= t.time <= end]
    if not rows or rows[0].time != start:
        return None
    initial = rows[0].probability
    lower = float(Decimal(1)-Decimal(str(threshold)))
    if (side=="YES" and initial < threshold) or (side=="NO" and initial > lower):
        return None
    run = None
    previous = start
    for t in rows:
        if t.time-previous > max_gap:
            return None
        opposite = t.probability <= lower if side=="YES" else t.probability >= threshold
        if opposite:
            if run is None:
                run=t.time
            if t.time-run >= persistence:
                return True
        else:
            run=None
        previous=t.time
    return False if previous == end else None


@dataclass(frozen=True)
class RecallExample:
    contract: str
    asset: str
    model: str
    event_definition: str
    side: str
    horizon: int
    seconds_remaining: float
    observed_at: float
    label_available_at: float
    features: Mapping[str, float]
    flipped: bool


def recall_flip(examples: Sequence[RecallExample], *, contract: str, asset: str,
                model: str, event_definition: str, side: str, horizon: int,
                seconds_remaining: float, asof: float, features: Mapping[str,float],
                time_band: float = 30, neighbors: int = 100,
                minimum: int = 40, max_distance: float = 2):
    """Experimental nearest-neighbor flip-frequency estimate.
    Only labels available strictly before forecast time; one row per past contract.
    No arbitrary production weight. None means insufficient comparable observations.
    """
    if (not features or not all(_finite(v) for v in features.values())
        or not all(_finite(x) for x in (asof,seconds_remaining,time_band,max_distance))
        or side not in ("YES","NO") or not isinstance(horizon,int)
        or not isinstance(neighbors,int) or not isinstance(minimum,int)
        or not (0<horizon<seconds_remaining and time_band>=0 and max_distance>0
                and neighbors>=minimum>=2)):
        raise ValueError("invalid recall request")
    eligible={}
    for row in examples:
        if (row.contract == contract or (row.asset,row.model,row.event_definition,row.side,row.horizon)
            != (asset,model,event_definition,side,horizon)):
            continue
        if not all(_finite(x) for x in (row.observed_at,row.label_available_at,row.seconds_remaining)):
            continue
        if not (row.observed_at+horizon <= row.label_available_at < asof
                and row.seconds_remaining>horizon
                and abs(row.seconds_remaining-seconds_remaining)<=time_band):
            continue
        if type(row.flipped) is not bool or not all(k in row.features and _finite(row.features[k]) for k in features):
            continue
        # Choose closest time remaining, then earliest observation: no outcome-based selection.
        key=(abs(row.seconds_remaining-seconds_remaining),row.observed_at)
        if row.contract not in eligible or key<eligible[row.contract][0]:
            eligible[row.contract]=(key,row)
    pool=[v[1] for v in eligible.values()]
    if len(pool)<minimum:
        return None
    # Fit robust scales only on prior eligible examples; omit constant dimensions.
    scales={}
    for k in features:
        med=median([r.features[k] for r in pool])
        mad=median([abs(r.features[k]-med) for r in pool])
        if mad>0:
            scales[k]=1.4826*mad
        elif any(r.features[k]!=med for r in pool):
            return None  # sparse variable needs a separately specified scale
        elif features[k]!=med:
            return None  # out of support
    if not scales:
        return None
    scored=[]
    for row in pool:
        d=sqrt(sum(((row.features[k]-features[k])/s)**2 for k,s in scales.items())/len(scales))
        if d<=max_distance:
            scored.append((d,row.observed_at,row.contract,row.flipped))
    selected=sorted(scored)[:neighbors]
    n=len(selected)
    if n<minimum:
        return None
    hits=sum(x[3] for x in selected)
    return {"version":VERSION,"status":"experimental","flip_frequency":hits/n,
            "matched_contracts":n,"eligible_contracts":len(pool),"events":hits,
            "max_selected_distance":selected[-1][0],"horizon_seconds":horizon,
            "features_used":sorted(scales)}
