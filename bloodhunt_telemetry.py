"""Shared scan telemetry; no change to trading rules."""
from collections import Counter
from datetime import datetime, timezone
from bloodhunt_engine import screen, step, FEE, SLIPPAGE

def scan_summary(pools):
    counts=Counter(screen(p) for p in pools)
    return {"discovered":len(pools),"qualified":counts.pop("Candidate",0),"rejections":dict(counts)}

def run_scan(state,pools,errors,lookup,auto=True,now=None):
    now=now or datetime.now(timezone.utc)
    before=len(state["history"])
    if auto and (pools or state["positions"]):
        decisions=step(state,pools,lookup,now)
    elif not pools and errors:
        decisions=["Discovery failed; no new entries"]
    elif not auto:
        decisions=["Research only; paper orders paused"]
    else:
        decisions=["No supported pools returned"]
    trades=state["history"][before:]
    if not pools and errors:
        status="FEED ERROR"
    elif any(t["side"]=="SELL" for t in trades):
        status="SOLD"
    elif any(t["side"]=="BUY" for t in trades):
        status="BOUGHT"
    elif not auto:
        status="RESEARCH"
    elif state["positions"]:
        status="HOLDING"
    else:
        status="NO TRADE"
    result={"at":now.isoformat(),"status":status,**scan_summary(pools),"decisions":decisions,"errors":errors,"new_trades":len(trades)}
    state["telemetry"]=result
    state["feed_errors"]=errors
    state["candidates"]=[{**p,"screen":screen(p)} for p in pools[:40]]
    state["scan_count"]=state.get("scan_count",0)+1
    return result

def position_rows(state):
    rows=[]
    for p in state["positions"].values():
        net=p["quantity"]*p["last_price"]*(1-SLIPPAGE)*(1-FEE)
        rows.append({"Token":p["name"],"Network":p["network"],"Cost ($)":p["cost"],"Last mark ($)":net,"Est. P&L ($)":net-p["cost"],"Est. P&L (%)":100*(net/p["cost"]-1),"Quote observed (UTC)":p["last_quote_at"]})
    return rows
