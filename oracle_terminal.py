"""Streaming TradingView component with a stable chart across fragment renders."""

from pathlib import Path

import streamlit as st

from oracle_chart import chart_payload
from oracle_leviathan_overlay import markers_for_bars

# A static, repository-owned module. Market data is serialized separately by Streamlit.
JAVASCRIPT = Path(__file__).resolve().parent / "static" / "oracle" / "terminal.js"
chart_component = st.components.v2.component(
    "atlas_live_chart",
    html="""<div class="oracle-terminal-chart" aria-label="Oracle candlestick chart"></div>
    <div class="oracle-terminal-error" role="status"></div>
    <div class="oracle-terminal-latency"></div>
    <a href="https://www.tradingview.com/" target="_blank" rel="noopener noreferrer">
    TradingView Lightweight Charts™ · Copyright © 2025 TradingView, Inc.</a>""",
    css=""".oracle-terminal-chart { height: clamp(235px, 44vh, 370px); }
    .oracle-terminal-latency { font-size: .72rem; color: #dcb5c4; }
    a { color: #e9aebb; font-size: .75rem; }""",
    js=JAVASCRIPT.read_text() + "\nexport default function(component) { void renderTerminal(component); }",
)


def live_chart(asset, candles, model, markers, limit, quote):
    data = chart_payload(candles, model, markers, limit)
    event = quote.get("event") or {}
    data.update(asset=asset, range=limit, price=quote.get("price"), status=quote["status"],
                trade_time=event.get("source"), received=event.get("received"))
    chart_component(key="oracle_terminal_chart", data=data)


def benchmark_chart(terms, ticks, marker_state=None):
    # These are published index points, represented as flat one-second bars.
    bars = {}
    for tick in ticks:
        when, price = tick["source_ms"] // 1000, tick["price"]
        bars[when] = {"time": when, "open": price, "high": price, "low": price, "close": price}
    last = ticks[-1]
    chart_component(key="oracle_kalshi_index_chart", data={
        "asset": terms.index, "range": 180, "bars": list(bars.values()),
        "markers": markers_for_bars(marker_state, bars) if marker_state else [],
        "price": last["price"], "status": "Live", "received": last["received"],
        "trade_time": last["source_ms"] / 1000, "source_label": "Index",
        "target": {"price": float(terms.target), "title": "Kalshi target", "id": terms.ticker},
    })

def micro_chart(asset, ticker, snapshot):
    # Trades contribute OHLC. Both empty and unverified seconds stay whitespace.
    allowed = ("time", "open", "high", "low", "close")
    bars = [{key: value for key, value in row.items() if key in allowed} for row in snapshot["bars"]]
    chart_component(key="oracle_micro_candles", data={
        "asset": f"{asset}:{ticker}:micro", "range": 600, "bars": bars, "markers": [],
        "price": None, "status": "Observed executions", "seconds_visible": True,
    })
