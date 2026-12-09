"""Research-only future Kalshi YES midpoint forecasting.
Use contemporaneous verified book snapshots. No trading or settlement claims.
"""
import math
import numpy as np
from oracle_quant_math import kalshi_mid

def _row(r,horizon):
    mid,spread=kalshi_mid(float(r["yes_bid"]),float(r["no_bid"]))
    endmid,_=kalshi_mid(float(r["future_yes_bid"]),float(r["future_no_bid"]))
    t=float(r["as_of"]); f=float(r["future_as_of"]); close=float(r["close"])
    received=float(r["received"]); future_received=float(r["future_received"])
    # Exact horizon labels; never use future receipt as a feature.
    if not all(map(math.isfinite,(t,f,close,received,future_received))) or not t<=received<=t+1 or not f<=future_received<=f+1 or not t<f<close or abs(f-t-horizon)>0.001:
        raise ValueError("invalid quote observation horizon or freshness")
    p=float(r["shadow_probability"]); imbalance=float(r["imbalance"])
    if not 0<=p<=1 or not -1<=imbalance<=1 or not 0<close-t<=900:
        raise ValueError("invalid features")
    return [mid,spread,p-mid,imbalance,(close-t)/900],endmid-mid,t,future_received,close

def evaluate(rows,horizon=30,min_train=100,min_test=50,alpha=10.,holdout_start=None):
    """Single asset/horizon only. One example per contract, chronological split.
    Keep separate untouched future holdout before deployment or tuning.
    Fit ridge on price changes; compare with no-change midpoint.
    """
    if horizon not in (1,5,10,30,60) or not math.isfinite(alpha) or alpha<=0 or min_train<2 or min_test<2:
        raise ValueError("invalid settings")
    seen=set(); data=[]; assets=set()
    for row in rows:
        if row["ticker"] in seen:
            raise ValueError("one example per contract for this evaluation")
        seen.add(row["ticker"]); assets.add(row["asset"])
        data.append(_row(row,horizon))
    if len(assets)>1:
        raise ValueError("evaluate one asset at a time")
    data.sort(key=lambda r:r[4])
    if len(data)<min_train+min_test:
        return {"status":"insufficient_sample","n":len(data)}
    if holdout_start is not None:
        if not math.isfinite(holdout_start):
            raise ValueError("invalid holdout date")
        split = sum(row[2] < holdout_start for row in data)
        data.sort(key=lambda row: row[2])
    else:
        split = max(min_train, int(len(data) * .75))
        if len(data) - split < min_test:
            split = len(data) - min_test
    test = data[split:]
    if len(test) < min_test:
        return {"status": "insufficient_fixed_holdout", "n": len(test)}
    earliest=min(r[2] for r in test)
    train=[r for r in data[:split] if r[3]<earliest]
    if len(train)<min_train:
        return {"status":"insufficient_purged_training","n":len(train)}
    x=np.array([r[0] for r in train]); y=np.array([r[1] for r in train])
    mu=x.mean(axis=0); scale=x.std(axis=0); scale[scale<1e-12]=1.
    z=(x-mu)/scale; intercept=y.mean()
    w=np.linalg.solve(z.T@z+alpha*np.eye(z.shape[1]),z.T@(y-intercept))
    a=np.array([r[0] for r in test]); change=np.array([r[1] for r in test])
    forecast=np.clip(a[:,0]+intercept+((a-mu)/scale)@w,0,1)
    actual=a[:,0]+change
    result = {"status":"research_evaluated_not_promoted","horizon_seconds":horizon,
        "train_contracts":len(train),"test_contracts":len(test),
        "candidate_mae_cents":float(100*np.mean(abs(forecast-actual))),
        "no_change_mae_cents":float(100*np.mean(abs(change))),
        "candidate_rmse_cents":float(100*np.sqrt(np.mean((forecast-actual)**2))),
        "no_change_rmse_cents":float(100*np.sqrt(np.mean(change**2))),
        "model":{"mean":mu.tolist(),"scale":scale.tolist(),"weights":w.tolist(),"intercept":float(intercept)}}
    if holdout_start is not None:
        # Fixed configuration, comparison only. Neither holdout selects a model.
        from sklearn.ensemble import HistGradientBoostingRegressor
        challenger = HistGradientBoostingRegressor(max_iter=100, max_leaf_nodes=7,
                                                  l2_regularization=10, early_stopping=False)
        challenger.fit(x, y)
        nonlinear = np.clip(a[:, 0] + challenger.predict(a), 0, 1)
        result["gradient_boosting_mae_cents"] = float(100 * np.mean(abs(nonlinear - actual)))
        result["gradient_boosting_rmse_cents"] = float(100 * np.sqrt(np.mean((nonlinear - actual)**2)))
    return result
