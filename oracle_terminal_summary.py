"""Presentation-only payload for the compact contract terminal."""
import math
from oracle_quant_adapter import settlement_call
from market_dashboard import countdown


def number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


REVERSAL_MARKER_SCHEMA = 1


def terminal_summary(asset, terms, market, research, quote, reversal, now, confirmed=None):
    p = number(research.get("probability_yes"))
    if p is not None and not 0 <= p <= 1:
        p = None
    current = settlement_call(p)
    if current == "NEUTRAL":
        current = "WEAK YES" if p > .5 else "WEAK NO" if p < .5 else "NEUTRAL"
    prices = {}
    for side in ("yes", "no"):
        for kind in ("bid", "ask"):
            field = f"{side}_{kind}"
            v = number(quote.get(field))
            prices[field] = v if v is not None and 0 <= v <= 1 else None
    source = quote.get("event") or {}
    source_at, received = number(source.get("source")), number(source.get("received"))
    live = (quote.get("status") == "Live" and terms is not None
            and (quote.get("contract") or {}).get("ticker") == terms.ticker
            and source_at is not None and received is not None
            and now.timestamp() - 3 <= source_at <= received <= now.timestamp())
    # Stored market metadata may have no synchronized book: never label that live.
    quote_status = "Live" if live else ("Unverified timing" if quote.get("status") == "Live" else quote.get("status", "Unavailable"))
    if not live:
        prices = {field: None for field in prices}
    volume = quote.get("volume_observation") or {}
    vol_source, vol_received = number(volume.get("source")), number(volume.get("received"))
    vol = number(volume.get("volume")) if (live and vol_source is not None and vol_received is not None
        and now.timestamp() - 3 <= vol_source <= vol_received <= now.timestamp()) else None
    public = research.get("source") == "coinbase-guide"
    return {"asset": asset, "ticker": terms.ticker if terms else market.get("ticker", ""),
            "countdown": countdown(market.get("close"), now.timestamp()),
            "strike": float(terms.target) if terms else None,
            "probability_yes": p, "live_lean": current,
            "forecast_time": number(research.get("source_ms")) / 1000 if number(research.get("source_ms")) is not None else None,
            "forecast_received": number(research.get("received")),
            "forecast_reason": research.get("reason") if p is None or public else None,
            "quote_status": quote_status, "quote_time": source_at if live else None,
            "quote_received": received if live else None, "server_time": now.timestamp(),
            "contract_close": terms.closes.isoformat() if terms else None,
            "contract_open": terms.opened.isoformat() if terms else None, **prices,
            "reversal": reversal.get("state", "Waiting"), "volume": vol,
            "confirmed": confirmed if confirmed is not None else {"label": "NOT AVAILABLE", "detail": "Confirmed-call research is BTC only."}}


def terminal_overlays(terms, research, summary, now, quote):
    """Only attach current contract observations and existing indicator outputs."""
    import streamlit as st

    from oracle_jsonl import utc

    out = {"structure": (research.get("prime") or {}).get("structure", {}).get("5"),
           "ema": (research.get("factors") or {}).get("visual")}
    flow = quote.get("leviathan") or {}
    source, receipt = number(flow.get("source")), number(flow.get("received"))
    if source is not None and receipt is not None and now.timestamp() - 3 <= source <= receipt <= now.timestamp():
        pressure = number((flow.get("windows") or {}).get("5", {}).get("imbalance"))
        if pressure is not None and -1 <= pressure <= 1:
            out["pressure"] = pressure
    timeline = st.session_state.get("oracle_reversal_timeline", {})
    if timeline.get("ticker") == terms.ticker:
        out["reversals"] = [
            {"time": int(row["stamp"]), "event": row["event"], "text": row["state"],
             "side": (row["dominant"] if row["event"] == "confirmed"
                      else {"YES": "NO", "NO": "YES"}.get(row["dominant"]))}
            for row in timeline.get("events", [])
            if row.get("event") in ("warning", "confirmed")
        ]
    call = summary.get("confirmed") or {}
    if call.get("ticker") == terms.ticker and call.get("recorded_at") and call.get("side"):
        out["confirmed"] = {"time": int(utc(call["recorded_at"]).timestamp()), "side": call["side"]}
    aegis = research.get("aegis") or {}
    adjusted, raw = aegis.get("adjusted"), aegis.get("raw")
    if adjusted is not None and raw is not None and (adjusted >= .5) != (raw >= .5):
        out["aegis"] = {"time": int(now.timestamp()), "text": "Aegis and Gaussian disagree"}
    return out
