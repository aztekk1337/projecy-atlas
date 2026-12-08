"""Read-only reference snapshots; no execution."""
import math
from datetime import datetime, timezone
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen

SERIES = {"BTC":"KXBTC15M", "ETH":"KXETH15M", "SOL":"KXSOL15M", "XRP":"KXXRP15M"}
def timestamp(value):
    try:
        t=datetime.fromisoformat(value.replace("Z","+00:00"))
        return t.astimezone(timezone.utc) if t.tzinfo else None
    except (ValueError, TypeError, AttributeError):
        return None

def probability(value):
    try:
        v=float(value)
        return v if math.isfinite(v) and 0<=v<=1 else None
    except (ValueError, TypeError, OverflowError):
        return None

def parse_markets(payload, asset, now):
    rows=[]
    for m in payload.get("markets",[]):
        if not isinstance(m,dict):
            continue
        ticker=m.get("ticker")
        start,end=timestamp(m.get("open_time")),timestamp(m.get("close_time"))
        if not isinstance(ticker,str) or not ticker.startswith(SERIES[asset]+"-"):
            continue
        if m.get("status") not in ("active","open") or not start or not end or not start<=now<end:
            continue
        bid,ask=probability(m.get("yes_bid_dollars")),probability(m.get("yes_ask_dollars"))
        mid=(bid+ask)/2 if bid is not None and ask is not None and 0<bid<=ask<1 else None
        rows.append(dict(ticker=ticker,title=str(m.get("title") or ticker),close=end.isoformat(),yes_bid=bid,yes_ask=ask,no_bid=probability(m.get("no_bid_dollars")),no_ask=probability(m.get("no_ask_dollars")),mid=mid,rules=str(m.get("rules_primary") or ""),observed=now.isoformat()))
    return sorted(rows,key=lambda x:x["close"])

def kalshi_markets(asset):
    if asset not in SERIES:
        return [],"Unsupported asset."
    try:
        url="https://external-api.kalshi.com/trade-api/v2/markets?"+urlencode(dict(series_ticker=SERIES[asset],status="open",limit=100))
        with urlopen(Request(url,headers={"Accept":"application/json","User-Agent":"AtlasOracle/1.0"}),timeout=7) as response:
            return parse_markets(json.loads(response.read(2000000)),asset,datetime.now(timezone.utc)),""
    except Exception as exc:
        return [],"Kalshi feed unavailable: "+type(exc).__name__

def intraday(symbol):
    from market_data import valid_symbol
    import yfinance as yf
    import pandas as pd
    if not valid_symbol(symbol):
        return None,"Invalid ticker."
    try:
        ticker=yf.Ticker(symbol)
        frame=ticker.history(period="5d",interval="1m",auto_adjust=False,prepost=False,timeout=7)
        if ticker.history_metadata.get("currency")!="USD" or frame.empty or frame.index.tz is None:
            return None,"No USD intraday data."
        frame=frame.sort_index()
        frame=frame.loc[~frame.index.duplicated(keep="last")]
        frame=frame.loc[frame.Close.map(lambda v:math.isfinite(v) and v>0)]
        now=pd.Timestamp.now(tz="UTC")
        frame=frame.loc[frame.index.tz_convert("UTC")<=now]
        if frame.empty:
            return None,"No valid intraday bars."
        return dict(price=float(frame.Close.iloc[-1]),at=frame.index[-1].tz_convert("UTC").isoformat(),observed=now.isoformat(),chart=frame.Close.tail(120),history=frame.Close),""
    except Exception as exc:
        return None,"Intraday feed unavailable: "+type(exc).__name__
