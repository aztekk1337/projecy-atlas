"""Streaming TradingView component with a stable chart across fragment renders."""

from pathlib import Path

import streamlit as st

from oracle_chart import chart_payload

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
