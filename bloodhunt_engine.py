"""BLOODHUNT educational paper model. No execution on a blockchain."""
import math
from datetime import datetime, timezone

START=50.0
ENTRY=5.0
MAX_POSITIONS=2
FEE=.005
SLIPPAGE=.02
MIN_LIQUIDITY=50000
MIN_VOLUME=10000
MIN_AGE=30
MIN_SELLS=10
STOP=.10
TARGET=.20
MAX_HOLD_MINUTES=360
MIN_INTERVAL=120

def numeric(x):
    return isinstance(x,(float,int)) and not isinstance(x,bool) and math.isfinite(x)

def fresh():
    return {"cash":START,"positions":{},"history":[],"last_scan":None,"decisions":[]}

def screen(p):
    for k in ("price","liquidity","volume","momentum","age_minutes","buys","sells"):
        if not numeric(p.get(k)):
            return "Missing metrics"
    if p["price"]<=0 or p["age_minutes"]<MIN_AGE:
        return "Too new or invalid price"
    if p["liquidity"]<MIN_LIQUIDITY:
        return "Low liquidity"
    if p["volume"]<MIN_VOLUME:
        return "Low hourly volume"
    if p["sells"]<MIN_SELLS or p["buys"]<10:
        return "Insufficient two-way activity"
    if not 3<=p["momentum"]<=35:
        return "Outside test momentum range"
    return "Candidate"

def check(p,q):
    if not q or not numeric(q.get("price")) or q["price"]<=0:
        return False
    return abs(q["price"]/p["price"]-1)<=.10 and numeric(q.get("liquidity")) and q["liquidity"]>=MIN_LIQUIDITY and numeric(q.get("sells")) and q["sells"]>=MIN_SELLS

def step(state,pools,lookup,now=None,*,screen_pool=screen,min_interval=MIN_INTERVAL,exit_rule=None):
    now=now or datetime.now(timezone.utc)
    if state["last_scan"]:
        last=datetime.fromisoformat(state["last_scan"])
        if (now-last).total_seconds()<min_interval:
            return ["Skipped duplicate/early scan"]
    decisions=[]
    exited=set()
    # Positions remain open when no trustworthy exit quote exists.
    for key, pos in list(state["positions"].items()):
        q=lookup(pos)
        if not q or not numeric(q.get("price")) or q["price"]<=0:
            decisions.append(key+": exit quote unavailable; value unknown")
            continue
        pos["last_price"]=q["price"]
        pos["last_quote_at"]=q["observed"]
        if not numeric(q.get("liquidity")) or q["liquidity"]<10000 or not numeric(q.get("sells")) or q["sells"]<1:
            decisions.append(key+": impaired pool; no assumed exit")
            continue
        net=pos["quantity"]*q["price"]*(1-SLIPPAGE)*(1-FEE)
        elapsed=(now-datetime.fromisoformat(pos["opened"])).total_seconds()/60
        change=net/pos["cost"]-1
        reason = (exit_rule(pos, change, elapsed) if exit_rule else
                  ("Loss limit" if change <= -STOP else "Gain target" if change >= TARGET else
                   "Time limit" if elapsed >= MAX_HOLD_MINUTES else None))
        if reason:
            state["cash"]+=net
            state["history"].append({"time":now.isoformat(),"id":key,"name":pos["name"],"side":"SELL","amount":net,"pnl":net-pos["cost"],"price":q["price"], **({"reason": reason, "profile": pos.get("profile", "baseline")} if exit_rule else {})})
            del state["positions"][key]
            exited.add(key)
            decisions.append(key+": simulated exit")
    held_tokens={(p["network"],p["token"]) for p in state["positions"].values()}
    checked=0
    for p in pools:
        if len(state["positions"])>=MAX_POSITIONS or state["cash"]<ENTRY or checked>=4:
            break
        key=p["id"]
        identity=(p["network"],p["token"])
        if key in state["positions"] or key in exited or identity in held_tokens or screen_pool(p)!="Candidate":
            continue
        checked+=1
        q=lookup(p)
        if not check(p,q):
            decisions.append(key+": second-source check failed")
            continue
        quantity=ENTRY*(1-FEE)/(q["price"]*(1+SLIPPAGE))
        if not numeric(quantity) or quantity<=0:
            continue
        state["cash"]-=ENTRY
        state["positions"][key]={**{k:p[k] for k in ("id","network","address","token","name")},"quantity":quantity,"cost":ENTRY,"opened":now.isoformat(),"last_price":q["price"],"last_quote_at":q["observed"], **({"profile": p.get("profile", "baseline")} if exit_rule else {})}
        held_tokens.add(identity)
        state["history"].append({"time":now.isoformat(),"id":key,"name":p["name"],"side":"BUY","amount":ENTRY,"price":q["price"],"pnl":None, **({"profile": p.get("profile", "baseline"), "reason": p.get("horizon_reason", "Volume burst")} if exit_rule else {})})
        decisions.append(key+": simulated entry")
    state["last_scan"]=now.isoformat()
    state["decisions"]=decisions or ["No simulated trade"]
    return state["decisions"]

def estimated_equity(state):
    return state["cash"]+sum(p["quantity"]*p["last_price"]*(1-SLIPPAGE)*(1-FEE) for p in state["positions"].values())
