"""Score immutable Atlas Kalshi prediction exports. Python standard library only.
CSV columns: ticker, asset, checkpoint_minutes, model_version, issued_at,
close_at, settled_at, probability_yes, result, market_midpoint.
Use ISO timestamps with timezone and 0..1 probabilities. Blank midpoint allowed.
Run: python atlas_probability_audit.py predictions.csv
"""
import csv, json, sys, math
from collections import defaultdict, Counter
from datetime import datetime
from statistics import mean
from random import Random
def stamp(s):
    t=datetime.fromisoformat(s.replace("Z","+00:00"))
    if t.tzinfo is None: raise ValueError("timezone missing")
    return t
def prob(s):
    p=float(s)
    if not math.isfinite(p) or not 0<=p<=1: raise ValueError("invalid probability")
    return p
def metrics(pairs):
    def loss(p,y):
        p=min(1-1e-12,max(1e-12,p))
        return -y*math.log(p)-(1-y)*math.log1p(-p)
    decided=[(p,y) for p,y in pairs if p<=.45 or p>=.55]
    return dict(n=len(pairs),brier=mean((p-y)**2 for p,y in pairs),
                log_loss=mean(loss(p,y) for p,y in pairs),
                accuracy=mean((p>.5)==bool(y) for p,y in decided) if decided else None,
                coverage=len(decided)/len(pairs))
def intervals(rows, replications=1000):
    """Paired Brier differences sampled by contract and by nearby time blocks."""
    if len(rows) < 20:
        return None
    differences = [(p-y)**2 - (m-y)**2 for _, p, y, m in sorted(rows)]
    n = len(differences)
    rng = Random(31)
    bounds = {}
    for label, size in (("contract", 1), ("time_block", max(2, round(n ** (1/3))))):
        samples = []
        for _ in range(replications):
            starts = [rng.randrange(n) for _ in range(math.ceil(n / size))]
            samples.append(mean([differences[(start + offset) % n]
                                 for start in starts for offset in range(size)][:n]))
        samples.sort()
        bounds[label] = [samples[24], samples[974]]
    return bounds


def audit(rows):
    groups=defaultdict(list); seen=set(); excluded=Counter()
    for r in rows:
        try:
            t,a,v=(r[k].strip() for k in ("ticker","asset","model_version"))
            if not all((t,a,v)): raise ValueError("missing identity")
            h=float(r["checkpoint_minutes"])
            if h not in (15,10,5,3,1,.5): raise ValueError("invalid checkpoint")
            i,c,s=(stamp(r[k]) for k in ("issued_at","close_at","settled_at"))
            if not i<c<=s: raise ValueError("invalid chronology")
            if not 0<=h*60-(c-i).total_seconds()<15: raise ValueError("outside checkpoint")
            result=r["result"].strip().lower()
            if result not in ("yes","no"): raise ValueError("not binary settled")
            p=prob(r["probability_yes"])
            m=prob(r["market_midpoint"]) if r["market_midpoint"].strip() else None
            signal = None
            if r.get("reference_price", "").strip() and r.get("target", "").strip():
                index, target = float(r["reference_price"]), float(r["target"])
                if math.isfinite(index) and math.isfinite(target) and min(index, target) > 0:
                    signal = 1. if index >= target else 0.
            key=(t,h,v)
            if key in seen: raise ValueError("duplicate checkpoint")
            seen.add(key)
            groups[a,h,v].append((c,p,int(result=="yes"),m,signal))
        except (ValueError,KeyError,TypeError,AttributeError) as e:
            excluded[str(e)]+=1
    report=[]
    for (a,h,v),rows in sorted(groups.items()):
        matched=[(c,p,y,m) for c,p,y,m,_ in rows if m is not None]
        r=dict(asset=a,checkpoint_minutes=h,model_version=v,
               oracle_all=metrics([(p,y) for _,p,y,_,_ in rows]),
               random_direction=metrics([(.5,y) for _,_,y,_,_ in rows]), matched_n=len(matched))
        index_matched = [(p,y,signal) for _,p,y,_,signal in rows if signal is not None]
        if index_matched:
            r["index_matched"] = metrics([(signal,y) for _,y,signal in index_matched])
            r["oracle_index_matched"] = metrics([(p,y) for p,y,_ in index_matched])
        if matched:
            r["oracle_matched"]=metrics([(p,y) for _,p,y,m in matched])
            r["market_matched"]=metrics([(m,y) for _,p,y,m in matched])
            r["paired_brier_difference"]=r["oracle_matched"]["brier"]-r["market_matched"]["brier"]
            r["paired_brier_ci_95"] = intervals(matched)
        report.append(r)
    return dict(accepted=len(seen),excluded=dict(excluded),groups=report,
      limitations="Requires trusted immutable pre-expiry records and official outcomes; cannot verify midpoint provenance, missing forecast coverage or live deployment. Descriptive statistics only, not model-promotion evidence.")
if __name__=="__main__":
    with open(sys.argv[1],newline="",encoding="utf-8-sig") as f:
        print(json.dumps(audit(csv.DictReader(f)),indent=2,allow_nan=False))
