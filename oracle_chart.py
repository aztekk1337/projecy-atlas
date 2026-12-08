"""TradingView Lightweight Charts rendering with Oracle's own candle payload."""

import json

import pandas as pd

from oracle_feed import ASSETS

LIBRARY = "./app/static/tradingview/lightweight-charts-5.0.9.js"
INTEGRITY = "sha384-6/iv/tWhS2LqjhNmDWcisQfhsuS0IqxtaOo1ZnA8dzgpK1sYsn8Al1icSvt0qirp"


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
            marker = {
                "time": anchor, "position": "aboveBar",
                "color": "#69dec2" if p >= 0.5 else "#ff819c",
                "shape": "arrowUp" if p >= 0.5 else "arrowDown",
                "text": f"Oracle · {p:.1%} UP · 15m",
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


def chart_html(candles, forecast, history=(), limit=180, asset=None):
    payload = json.dumps(chart_payload(candles, forecast, history, limit), allow_nan=False)
    product = json.dumps(f"{asset}-USD" if asset in ASSETS else None)
    return f"""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
body {{ margin:0; background:#100912; color:#efdeea; font:13px system-ui,sans-serif; }}
#chart {{ height:350px; }}
a {{ color:#e7b0c8; }}
</style>
<div id="ticker"></div>
<div id="chart" aria-label="Coinbase USD candlesticks with Oracle forecast"></div>
<div id="status" role="status" hidden></div>
<a href="https://www.tradingview.com/" target="_blank" rel="noopener noreferrer">
TradingView Lightweight Charts™ · Copyright © 2025 TradingView, Inc.</a>
<script src="{LIBRARY}" integrity="{INTEGRITY}" crossorigin="anonymous"></script>
<script src="./app/static/oracle/ticker.js"></script>
<script>
const payload = {payload};
try {{
    const {{ createChart, CandlestickSeries, createSeriesMarkers }} = window.LightweightCharts;
    const chart = createChart(document.getElementById('chart'), {{
        autoSize: true,
        layout: {{ background: {{color:'#100912'}}, textColor:'#efdeea', attributionLogo: true }},
        grid: {{ vertLines: {{color:'#2c1828'}}, horzLines: {{color:'#2c1828'}} }},
        timeScale: {{ timeVisible: true, secondsVisible: false }},
    }});
    const candles = chart.addSeries(CandlestickSeries, {{
        upColor:'#57cbb3', downColor:'#e75f86',
        wickUpColor:'#57cbb3', wickDownColor:'#e75f86', borderVisible:false,
    }});
    candles.setData(payload.bars);
    if ({product} && window.attachOracleTicker) {{
        window.attachOracleTicker({product}, document.getElementById('ticker'), candles);
    }}
    if (payload.markers.length) createSeriesMarkers(candles, payload.markers);
    if (payload.bars.length > 180) {{
        chart.timeScale().setVisibleLogicalRange({{
            from: payload.bars.length - 180, to: payload.bars.length + 3,
        }});
    }} else {{
        chart.timeScale().fitContent();
    }}
}} catch (error) {{
    const status = document.getElementById('status');
    document.getElementById('chart').hidden = true;
    status.hidden = false;
    status.textContent = 'TradingView chart could not load. The Oracle data and forecast are shown below.';
}}
</script>
</html>"""
