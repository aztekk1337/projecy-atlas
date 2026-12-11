"""Read-only reference snapshots; no execution."""
import math
from datetime import datetime, timezone
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError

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

def nonnegative(value):
    try:
        v=float(value)
        return v if math.isfinite(v) and v>=0 else None
    except (ValueError,TypeError,OverflowError):
        return None

def parse_markets(payload, asset, now):
    return parse_series_markets(payload, SERIES[asset], now)


def parse_series_markets(payload, series_ticker, now):
    rows=[]
    for m in payload.get("markets",[]):
        if not isinstance(m,dict):
            continue
        ticker=m.get("ticker")
        start,end=timestamp(m.get("open_time")),timestamp(m.get("close_time"))
        if not isinstance(ticker,str) or not ticker.startswith(series_ticker+"-"):
            continue
        if m.get("status") not in ("active","open") or not start or not end or not start<=now<end:
            continue
        bid,ask=probability(m.get("yes_bid_dollars")),probability(m.get("yes_ask_dollars"))
        mid=(bid+ask)/2 if bid is not None and ask is not None and 0<bid<=ask<1 else None
        rows.append(dict(ticker=ticker,title=str(m.get("title") or ticker),
                         open=start.isoformat(),close=end.isoformat(),
                         status=m.get("status"),yes_label=str(m.get("yes_sub_title") or ""),
                         no_label=str(m.get("no_sub_title") or ""),
                         yes_bid=bid,yes_ask=ask,no_bid=probability(m.get("no_bid_dollars")),
                         no_ask=probability(m.get("no_ask_dollars")),mid=mid,
                         last=probability(m.get("last_price_dollars")),
                         volume=nonnegative(m.get("volume_fp")),
                         open_interest=nonnegative(m.get("open_interest_fp")),
                         yes_bid_size=nonnegative(m.get("yes_bid_size_fp")),
                         yes_ask_size=nonnegative(m.get("yes_ask_size_fp")),
                         floor_strike=nonnegative(m.get("floor_strike")),
                         strike_type=str(m.get("strike_type") or ""),
                         rules=str(m.get("rules_primary") or ""),
                         secondary_rules=str(m.get("rules_secondary") or ""),
                         observed=now.isoformat()))
    return sorted(rows,key=lambda x:x["close"])

def kalshi_markets(asset, throttled=None):
    if asset not in SERIES:
        return [],"Unsupported asset."
    try:
        cursor=""
        found={}
        # Bounded pagination: avoid missing an older active contract among newer listings.
        for _ in range(3):
            params=dict(series_ticker=SERIES[asset],status="open",limit=100)
            if cursor:
                params["cursor"]=cursor
            url="https://external-api.kalshi.com/trade-api/v2/markets?"+urlencode(params)
            with urlopen(Request(url,headers={"Accept":"application/json","User-Agent":"AtlasOracle/1.0"}),timeout=7) as response:
                payload=json.loads(response.read(2000000))
            if not isinstance(payload,dict) or not isinstance(payload.get("markets"),list):
                raise ValueError("Invalid market payload")
            for row in parse_markets(payload,asset,datetime.now(timezone.utc)):
                found[row["ticker"]]=row
            next_cursor=payload.get("cursor")
            if found or not next_cursor or next_cursor==cursor:
                return sorted(found.values(),key=lambda x:x["close"]),""
            cursor=next_cursor
        return [],"No current contract in the first three pages; discovery limited."
    except HTTPError as exc:
        if exc.code == 429 and throttled is not None:
            throttled(exc.headers.get("Retry-After") if exc.headers else None)
        return [],f"Kalshi feed unavailable: HTTP {exc.code}"+(" (rate limited)" if exc.code==429 else "")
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
