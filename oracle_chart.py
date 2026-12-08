"""TradingView Lightweight Charts rendering with Oracle's own candle payload."""

import pandas as pd


def chart_payload(candles, forecast, history=(), limit=180):
    # Feed timestamps identify the bar open; Oracle timestamps identify its close.
    bars = [
        {"time": int(at.timestamp()), "open": row.Open, "high": row.High,
         "low": row.Low, "close": row.Close}
        for at, row in candles.tail(limit).iterrows()
    ]
    marker = None
    if forecast:
        anchor = int((pd.Timestamp(forecast["at"]) - pd.Timedelta(minutes=1)).timestamp())
        if bars and bars[-1]["time"] == anchor:
            p = forecast["p_up"]
            label = "Oracle" if forecast.get("recorded", True) else "Unrecorded"
            marker = {
                "time": anchor, "position": "aboveBar",
                "color": "#69dec2" if p >= 0.5 else "#ff819c",
                "shape": "arrowUp" if p >= 0.5 else "arrowDown",
                "text": f"{label} · {p:.1%} UP · 15m",
            }
    bar_times = {bar["time"] for bar in bars}
    colors = {"Correct": "#69dec2", "Incorrect": "#ff819c", "Pending": "#e9bb80",
              "Unverifiable": "#a79ca8"}
    markers = []
    for row in history:
        at = int((pd.Timestamp(row["issued_at"]) - pd.Timedelta(minutes=1)).timestamp())
        if at not in bar_times or (marker and at == marker["time"]):
            continue
        status = row["status"]
        markers.append({"time": at, "position": "belowBar", "color": colors[status],
                        "shape": "arrowUp" if row["probability_up"] >= .5 else "arrowDown",
                        "text": f"{row['probability_up']:.0%} UP · {status}"})
    if marker:
        markers.append(marker)
    return {"bars": bars, "marker": marker, "markers": sorted(markers, key=lambda item: item["time"])}
