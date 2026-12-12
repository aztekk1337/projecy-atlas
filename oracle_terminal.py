"""Streaming TradingView component with a stable chart across fragment renders."""

from pathlib import Path

import streamlit as st

from oracle_chart import chart_payload
from oracle_leviathan_overlay import markers_for_bars

# A static, repository-owned module. Market data is serialized separately by Streamlit.
JAVASCRIPT = Path(__file__).resolve().parent / "static" / "oracle" / "terminal.js"
chart_component = st.components.v2.component(
    "atlas_live_chart",
    html="""<section class="oracle-terminal-shell" aria-label="Oracle market chart">
    <div class="oracle-terminal-toolbar">
      <div><span class="oracle-terminal-label">ORACLE / MARKET</span>
        <strong class="oracle-terminal-price">—</strong>
        <span class="oracle-terminal-delta"></span></div>
      <span class="oracle-terminal-status"></span>
    </div>
    <div class="oracle-terminal-controls">
      <div class="oracle-terminal-ranges" role="group" aria-label="Chart history">
        <button type="button" data-range="60">1m</button>
        <button type="button" data-range="180">3m</button>
        <button type="button" data-range="all" aria-pressed="true">All</button>
      </div>
      <div class="oracle-terminal-modes" role="group" aria-label="Chart display">
        <button type="button" data-mode="area" aria-pressed="true">Line</button>
        <button type="button" data-mode="candles">10s candles</button>
      </div>
      <button type="button" class="oracle-terminal-expand" aria-expanded="false" aria-label="Expand chart">⛶</button>
    </div>
    <div class="oracle-terminal-chart" aria-label="Oracle price chart"></div>
    <div class="oracle-terminal-error" role="status"></div>
    <div class="oracle-terminal-footer"><span class="oracle-terminal-latency"></span>
      <a href="https://www.tradingview.com/" target="_blank" rel="noopener noreferrer">
      TradingView Lightweight Charts™ · © 2025 TradingView, Inc.</a></div>
    </section>""",
    css="""* { box-sizing: border-box; }
    .oracle-terminal-shell { position: relative; z-index: 41; isolation: isolate; width: 100%; min-width: 0;
        display: flex; flex-direction: column; padding: 12px; gap: 8px; border: 1px solid #4c2838;
        border-radius: 14px; background: #100c12; color: #f4e9ef; }
    .oracle-terminal-toolbar { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; }
    .oracle-terminal-label { display: block; color: #a99aa7; font-size: .65rem; letter-spacing: .11em; }
    .oracle-terminal-price { font-size: clamp(1.25rem, 5vw, 1.9rem); line-height: 1.3; display: block; font-variant-numeric: tabular-nums; }
    .oracle-terminal-delta { display: block; color: #c7b6c2; font-size: .76rem; }
    .oracle-terminal-status { font-size: .65rem; color: #b9aeb9; background: #26202a; padding: 5px 7px; border-radius: 6px; white-space: nowrap; }
    .oracle-terminal-status[data-live="true"] { background: #16342c; color: #70e4ba; }
    .oracle-terminal-controls { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }
    .oracle-terminal-controls button { color: #cfc1ce; font: inherit; font-size: .73rem; background: #211923; border: 1px solid #3d2939; border-radius: 7px; min-height: 36px; padding: 6px 9px; cursor: pointer; }
    .oracle-terminal-controls button[aria-pressed="true"] { background: #4d2030; border-color: #b54b66; color: #fff; }
    .oracle-terminal-controls button:focus-visible { outline: 2px solid #f29bb4; outline-offset: 2px; }
    .oracle-terminal-ranges, .oracle-terminal-modes { display: flex; gap: 4px; }
    .oracle-terminal-controls [hidden] { display: none !important; }
    .oracle-terminal-expand { margin-left: auto; }
    .oracle-terminal-chart { width: 100%; min-width: 0; height: clamp(250px, 42vh, 410px); }
    .oracle-terminal-footer { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 3px; font-size: .68rem; color: #a99aa7; }
    .oracle-terminal-footer a { color: #c6a8b9; }
    .oracle-terminal-error:empty { display: none; }
    .oracle-terminal-shell.is-expanded { position: fixed; inset: max(8px, env(safe-area-inset-top)) 8px max(8px, env(safe-area-inset-bottom)); width: auto; z-index: 9999; }
    .oracle-terminal-shell.is-expanded .oracle-terminal-chart { flex: 1; height: auto; min-height: 0; }
    @media(max-width: 480px) { .oracle-terminal-shell { padding: 8px; } .oracle-terminal-controls button { min-height: 42px; padding: 6px 7px; } }
    """,
    js=JAVASCRIPT.read_text() + "\nexport default function(component) { void renderTerminal(component); }",
)


def live_chart(asset, candles, model, markers, limit, quote):
    data = chart_payload(candles, model, markers, limit)
    event = quote.get("event") or {}
    data.update(asset=asset, range=limit, price=quote.get("price"), status=quote["status"],
                trade_time=event.get("source"), received=event.get("received"))
    chart_component(key="oracle_terminal_chart", data=data)


def benchmark_chart(terms, ticks, marker_state=None):
    # Preserve observed index values; the frontend renders them as a continuous area series
    # or aggregates observed ticks into explicitly labeled ten-second OHLC bars.
    bars = {}
    for tick in ticks:
        when, price = tick["source_ms"] // 1000, tick["price"]
        bars[when] = {"time": when, "open": price, "high": price, "low": price, "close": price}
    last = ticks[-1]
    chart_component(key="oracle_kalshi_index_chart", data={
        "asset": terms.index, "range": 180, "bars": sorted(bars.values(), key=lambda bar: bar["time"]),
        "chart_type": "index", "precision": terms.precision, "seconds_visible": True,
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
