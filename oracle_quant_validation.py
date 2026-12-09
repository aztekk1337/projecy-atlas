"""Time-ordered comparison of frozen candidate and benchmark predictions."""
import math
import numpy as np

def compare(rows, min_contracts=100, bootstrap=2000, seed=31):
    """One row per asset/horizon/model/contract, supplied by Atlas archive.
    Each row has ticker, as_of, close, settled_at, outcome, candidate, baseline.
    Times are Unix seconds. Caller must enforce genuinely frozen forecasts and
    a holdout never used for fitting or tuning. Scores are paired on same rows.
    """
    if not 100<=bootstrap<=10000 or min_contracts<2:
        raise ValueError("invalid evaluation settings")
    seen=set(); checked=[]
    for row in rows:
        t=row["ticker"]; p=float(row["candidate"]); b=float(row["baseline"])
        y=row["outcome"]
        if t in seen:
            raise ValueError("duplicate contract: stratify by horizon first")
        if y not in (0,1) or not 0<=p<=1 or not 0<=b<=1 or not row["as_of"]<row["close"]<=row["settled_at"]:
            raise ValueError("invalid forecast or outcome")
        seen.add(t); checked.append((row["close"],p,b,y))
    if len(checked)<min_contracts:
        return {"status":"insufficient_sample","n":len(checked)}
    checked.sort()
    _,p,b,y=np.asarray(checked,dtype=float).T
    d=(b-y)**2-(p-y)**2
    # Circular moving-block bootstrap, preserves some neighboring dependence.
    n=len(d); block=max(2,round(n**(1/3)))
    rng=np.random.default_rng(seed)
    stats=[]
    for _ in range(bootstrap):
        start=rng.integers(0,n,size=math.ceil(n/block))
        idx=((start[:,None]+np.arange(block))%n).ravel()[:n]
        stats.append(float(d[idx].mean()))
    lower,upper=np.quantile(stats,[.025,.975])
    def logloss(q):
        q=np.clip(q,1e-12,1-1e-12)
        return float(np.mean(-y*np.log(q)-(1-y)*np.log1p(-q)))
    return {"status":"evaluated_not_auto_promoted","n":n,
            "candidate_brier":float(np.mean((p-y)**2)),
            "baseline_brier":float(np.mean((b-y)**2)),
            "candidate_logloss":logloss(p),"baseline_logloss":logloss(b),
            "candidate_accuracy":float(np.mean((p>=.5)==y)),
            "baseline_accuracy":float(np.mean((b>=.5)==y)),
            "paired_brier_improvement":float(d.mean()),
            "approximate_95_interval":[float(lower),float(upper)],
            "bootstrap_block_contracts":block}
