"""Experimental 15-minute reference-price classifier, not a Kalshi outcome model."""
import math
import pandas as pd
from oracle_bocpd import BOCPD

HORIZON=15
VERSION="momentum-regime-v1"
MIN_TRAIN=40
MIN_TEST=20

def completed_closes(series, now):
    # Yahoo minute timestamps are bar starts; only completed bars are eligible.
    if not isinstance(series,pd.Series) or not isinstance(series.index,pd.DatetimeIndex) or series.index.tz is None:
        return pd.Series(dtype=float)
    s=pd.to_numeric(series,errors="coerce").copy()
    s.index=s.index.tz_convert("UTC")+pd.Timedelta(minutes=1)
    s=s.sort_index()
    s=s[~s.index.duplicated(keep="last")]
    s=s[s.index<=pd.Timestamp(now)]
    s=s[s.map(lambda x:math.isfinite(x) and x>0)]
    if s.empty:
        return s
    # Explicit missing minutes prevent accidental look-ahead or gap bridging.
    return s.asfreq("min")

def regimes(s):
    logs=s.map(lambda x:math.log(x) if pd.notna(x) else float("nan"))
    ret=logs.diff()
    vol=ret.rolling(30,min_periods=30).std()
    score=(logs-logs.shift(5))/(vol*math.sqrt(5))
    return score.map(lambda x: None if not math.isfinite(x) else ("up" if x>.5 else "down" if x<-.5 else "flat"))

def estimate(rows, regime):
    # Beta(5,5) prior shrinks small samples toward 50%.
    matches=[y for r,y in rows if r==regime]
    return (sum(matches)+5)/(len(matches)+10),len(matches)

def forecast(series, now):
    s=completed_closes(series,now)
    if len(s)<31 or s.empty:
        return None,"Insufficient completed minute data."
    if (pd.Timestamp(now)-s.index[-1]).total_seconds()>180:
        return None,"Latest completed bar is stale."
    r=regimes(s)
    current=r.iloc[-1]
    if current not in ("up","down","flat"):
        return None,"Insufficient continuous recent bars or zero volatility."
    # Fixed 15-minute grid means evaluation outcomes do not overlap.
    samples=[]
    for i in range(30,len(s)-HORIZON):
        if s.index[i].minute%HORIZON or r.iloc[i] not in ("up","down","flat"):
            continue
        a,b=s.iloc[i],s.iloc[i+HORIZON]
        if pd.isna(a) or pd.isna(b):
            continue
        samples.append((r.iloc[i],int(b>a)))
    split=int(len(samples)*.7)
    train,test=samples[:split],samples[split:]
    if len(train)<MIN_TRAIN or len(test)<MIN_TEST:
        return None,"Not enough non-overlapping historical windows."
    # Freeze training for the chronological holdout; refit only for current forecast.
    predictions=[(estimate(train,regime)[0],y) for regime,y in test]
    p,n=estimate(samples,current)
    if n<10:
        return None,"Too few comparable historical observations."
    brier=sum((p0-y)**2 for p0,y in predictions)/len(test)
    accuracy=sum((p0>=.5)==bool(y) for p0,y in predictions)/len(test)
    base=sum(y for _,y in train)/len(train)
    baseline=sum((base-y)**2 for _,y in predictions)/len(test)
    detector=BOCPD(hazard=1/30,max_run=60)
    logs=s.map(lambda x: math.log(x) if pd.notna(x) else float("nan"))
    for change in logs.diff().dropna().iloc[-60:]:
        detector.update(float(change))
    bocpd=detector.snapshot()
    return dict(version=VERSION,p_up=p,regime=current,similar=n,training=len(train),holdout=len(test),
                brier=brier,baseline_brier=baseline,accuracy=accuracy,
                at=s.index[-1].isoformat(),target=(s.index[-1]+pd.Timedelta(minutes=HORIZON)).isoformat(),
                reference=float(s.iloc[-1]),bocpd=bocpd,
                changepoint_probability=bocpd.get("changepoint_probability")),""

def record(log,asset,result):
    # No overlapping observations for one asset; do not overwrite predictions.
    at=pd.Timestamp(result["at"])
    if any(e["asset"]==asset and pd.Timestamp(e["target"])>at for e in log):
        return False
    if any(e["asset"]==asset and e["at"]==result["at"] for e in log):
        return False
    log.append(dict(asset=asset,at=result["at"],target=result["target"],reference=result["reference"],
                    p_up=result["p_up"],version=result["version"],outcome=None,status="pending"))
    return True

def resolve(log,asset,series,now):
    s=completed_closes(series,now)
    for e in log:
        if e["asset"]!=asset or e["status"]!="pending":
            continue
        target=pd.Timestamp(e["target"])
        if target>pd.Timestamp(now):
            continue
        value=s.get(target,float("nan"))
        if pd.notna(value):
            e["outcome"]=int(value>e["reference"])
            e["actual"]=float(value)
            e["status"]="resolved"
        elif pd.Timestamp(now)-target>pd.Timedelta(minutes=5):
            e["status"]="missing reference"

def results(log):
    done=[e for e in log if e["status"]=="resolved"]
    if not done:
        return dict(count=0,accuracy=None,brier=None)
    return dict(count=len(done),accuracy=sum((e["p_up"]>=.5)==bool(e["outcome"]) for e in done)/len(done),
                brier=sum((e["p_up"]-e["outcome"])**2 for e in done)/len(done))
