"""Yahoo Finance completed daily bars, never order execution."""
import math
import re
import pandas as pd
import yfinance as yf

SYMBOLS = ("SPY", "QQQ", "AAPL", "NVDA", "BTC-USD", "ETH-USD")

def valid_symbol(symbol):
    return bool(re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,19}", symbol))

def quote(symbol):
    if not valid_symbol(symbol):
        return None, "Invalid ticker."
    try:
        ticker = yf.Ticker(symbol)
        frame = ticker.history(period="2y", interval="1d", auto_adjust=False, timeout=10)
        meta = ticker.history_metadata
        if meta.get("currency") != "USD" or meta.get("instrumentType") not in ("EQUITY", "ETF", "CRYPTOCURRENCY", "MUTUALFUND"):
            return None, "Unsupported instrument or non-USD quote."
        today = pd.Timestamp.now(tz="America/New_York").date()
        frame = frame.sort_index()
        frame = frame.loc[~frame.index.duplicated(keep="last")]
        frame = frame[frame.index.date < today].copy()
        frame = frame.dropna(subset=["Open", "High", "Low", "Close"])
        if frame.empty or (today-frame.index[-1].date()).days > 7:
            return None, "No recent completed daily bar."
        # Use adjusted candles and adjusted MAs on the same scale.
        ratio = frame["Adj Close"] / frame["Close"] if "Adj Close" in frame else 1.0
        for column in ["Open", "High", "Low", "Close"]:
            frame[column] = frame[column] * ratio
        frame = frame[frame["Close"].map(lambda x: math.isfinite(x) and x > 0)]
        if frame.empty or (today-frame.index[-1].date()).days > 7:
            return None, "No valid completed daily bar."
        frame["SMA50"] = frame["Close"].rolling(50).mean()
        frame["SMA200"] = frame["Close"].rolling(200).mean()
        last = frame.iloc[-1]
        return {"price": float(last["Close"]), "fast": float(last["SMA50"]), "slow": float(last["SMA200"]), "date": str(frame.index[-1].date()), "chart": frame}, ""
    except Exception:
        return None, "Market history unavailable. Check the ticker or retry later."
