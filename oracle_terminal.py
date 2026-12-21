"""Streaming TradingView component with a stable chart across fragment renders."""

from pathlib import Path

import streamlit as st

from oracle_chart import chart_payload
from oracle_leviathan_overlay import markers_for_bars

# A static, repository-owned module. Market data is serialized separately by Streamlit.
JAVASCRIPT = Path(__file__).resolve().parent / "static" / "oracle" / "terminal.js"
PAPER_JS = JAVASCRIPT.with_name("paper.js")
PAPER_HTML = JAVASCRIPT.with_name("paper.html")
PAPER_CSS = JAVASCRIPT.with_name("paper.css")
COMPACT_REVERSAL_MARKERS = 1
chart_component = st.components.v2.component(
    "atlas_live_chart_compact_reversals",
    html="""<section class="oracle-terminal-shell" aria-label="Oracle market chart">
    <div class="oracle-terminal-toolbar">
      <div><span class="oracle-terminal-label">ORACLE / MARKET</span>
        <strong class="oracle-terminal-price">—</strong>
        <span class="oracle-terminal-delta"></span></div>
      <div class="oracle-terminal-meta" hidden>
        <div><span>TIME LEFT</span><strong data-summary="countdown">—</strong></div>
        <div><span>PRICE TO BEAT</span><strong data-summary="strike">—</strong></div>
      </div>
      <span class="oracle-terminal-status"></span>
    </div>
    <div class="oracle-terminal-overview" hidden>
      <div class="oracle-call-block">
        <span class="oracle-mini-label">CONFIRMED CALL</span>
        <strong class="oracle-call-direction" data-summary="call">—</strong>
        <span data-summary="call-detail" class="oracle-mini-detail"></span>
        <span data-summary="entry" class="oracle-mini-detail"></span>
      </div>
      <div class="oracle-prob-block">
        <div class="oracle-prob-head"><span class="oracle-mini-label">LIVE ESTIMATE</span><span data-summary="lean"></span></div>
        <div class="oracle-prob-numbers"><strong data-summary="yes">—</strong><strong data-summary="no">—</strong></div>
        <div class="oracle-prob-track" role="img" aria-label="Probability unavailable"><i></i></div>
        <span class="oracle-mini-detail">Experimental · not validated</span>
      </div>
    </div>
    <div class="oracle-terminal-quotes" hidden>
      <div><span>YES <small>bid / ask</small></span><strong data-summary="yes-quote">—</strong></div>
      <div><span>NO <small>bid / ask</small></span><strong data-summary="no-quote">—</strong></div>
      <div><span>CONTRACT VOLUME</span><strong data-summary="volume">—</strong></div>
    </div>
    <div class="oracle-terminal-controls">
      <div class="oracle-terminal-ranges" role="group" aria-label="Chart history">
        <button type="button" data-range="30">30s</button>
        <button type="button" data-range="60">1m</button>
        <button type="button" data-range="180">3m</button>
        <button type="button" data-range="300">5m</button>
        <button type="button" data-range="all" aria-pressed="true">Contract</button>
      </div>
      <div class="oracle-terminal-modes" role="group" aria-label="Chart display">
        <button type="button" data-mode="area" aria-pressed="true">Line</button>
        <button type="button" data-mode="candles">Candles</button>
      </div>
      <select class="oracle-terminal-source" aria-label="Chart data">
        <option value="index">Official index</option><option value="yes">Kalshi YES midpoint</option>
        <option value="no">Kalshi NO midpoint</option><option value="probability">Oracle YES probability</option>
      </select>
      <select class="oracle-terminal-aggregate" aria-label="Candle interval">
        <option value="5">5s</option><option value="10" selected>10s</option>
        <option value="15">15s</option><option value="30">30s</option><option value="60">1m</option>
      </select>
      <button type="button" class="oracle-terminal-live" aria-pressed="true">Live</button>
      <button type="button" class="oracle-terminal-reset">Reset view</button>
      <button type="button" class="oracle-terminal-auto" aria-pressed="true">Auto scale</button>
      <button type="button" class="oracle-terminal-expand" aria-expanded="false" aria-label="Expand chart">⛶</button>
    </div>
    <details class="oracle-terminal-overlays">
      <summary>Chart overlays</summary>
      <label><input type="checkbox" data-overlay="structure"> Support / resistance</label>
      <label><input type="checkbox" data-overlay="ema"> Current EMA 12 / 26</label>
      <label><input type="checkbox" data-overlay="leviathan" checked> Leviathan</label>
      <label><input type="checkbox" data-overlay="reversal" checked> Reversals</label>
      <label><input type="checkbox" data-overlay="confirmed" checked> Confirmed calls</label>
      <label><input type="checkbox" data-overlay="paper" checked> Browser paper trades</label>
    </details>
    <div class="oracle-terminal-tooltip" aria-live="off"></div>
    <div class="oracle-terminal-pressure" hidden></div>
    <div class="oracle-terminal-chart" aria-label="Oracle price chart"></div>
    <div class="oracle-terminal-error" role="status"></div>
    <div class="oracle-terminal-signal-strip" hidden>
      <div><span class="oracle-mini-label">REVERSAL</span> <span data-summary="reversal"></span></div>
      <div class="oracle-reversal-detail" hidden></div>
      <div><span class="oracle-mini-label">QUOTES</span> <span data-summary="quote-status"></span></div>
      <div class="oracle-terminal-recent" hidden><span class="oracle-mini-label">RECENT CALLS</span><span data-summary="recent"></span></div>
      <div data-summary="reason" class="oracle-terminal-reason"></div>
    </div>
    <div class="oracle-terminal-footer"><span class="oracle-terminal-latency"></span>
      <a href="https://www.tradingview.com/" target="_blank" rel="noopener noreferrer">
      TradingView Lightweight Charts™ · © 2025 TradingView, Inc.</a></div>
    """ + PAPER_HTML.read_text() + "</section>",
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
    .oracle-terminal-controls button, .oracle-terminal-controls select { color: #cfc1ce; font: inherit; font-size: .73rem; background: #211923; border: 1px solid #3d2939; border-radius: 7px; min-height: 36px; padding: 6px 9px; cursor: pointer; }
    .oracle-terminal-controls button[aria-pressed="true"] { background: #4d2030; border-color: #b54b66; color: #fff; }
    .oracle-terminal-controls button:focus-visible { outline: 2px solid #f29bb4; outline-offset: 2px; }
    .oracle-terminal-ranges, .oracle-terminal-modes { display: flex; gap: 4px; }
    .oracle-terminal-controls [hidden] { display: none !important; }
    .oracle-terminal-expand { margin-left: auto; }
    .oracle-terminal-chart { width: 100%; min-width: 0; height: clamp(250px, 42vh, 410px); }
    .oracle-terminal-overlays, .oracle-terminal-tooltip, .oracle-terminal-pressure { color: #c9b5c2; font-size: .7rem; }
    .oracle-terminal-overlays label { display: inline-flex; gap: 3px; margin: 4px 8px 0 0; }
    .oracle-terminal-tooltip { min-height: 1em; font-variant-numeric: tabular-nums; }
    .oracle-terminal-shell .atlas-paper { position: static; align-self: flex-end; }
    .oracle-terminal-shell .paper-pop { position: absolute; bottom: 49px; right: 10px; }
    .oracle-terminal-footer { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 3px; font-size: .68rem; color: #a99aa7; }
    .oracle-terminal-footer a { color: #c6a8b9; }
    .oracle-terminal-error:empty { display: none; }
    .oracle-terminal-shell.is-expanded { position: fixed; inset: max(8px, env(safe-area-inset-top)) 8px max(8px, env(safe-area-inset-bottom)); width: auto; z-index: 9999; }
    .oracle-terminal-shell.is-expanded .oracle-terminal-chart { flex: 1; height: auto; min-height: 0; }
    .oracle-terminal-shell [hidden] { display: none !important; }
    .oracle-terminal-shell.is-contract { border-color: #693343; background: #100c12; gap: 7px; }
    .is-contract .oracle-terminal-toolbar { align-items: center; flex-wrap: wrap; gap: 7px; }
    .is-contract .oracle-terminal-toolbar > div:first-child { flex: 1 1 125px; min-width: 0; }
    .is-contract .oracle-terminal-price { font-size: clamp(1.25rem, 5vw, 1.8rem); line-height: 1.24; }
    .is-contract .oracle-terminal-status { align-self: flex-start; }
    .oracle-terminal-meta { display: flex; gap: 14px; align-items: center; font-variant-numeric: tabular-nums; }
    .oracle-terminal-meta div { display: grid; gap: 2px; }
    .oracle-terminal-meta span, .oracle-mini-label { color: #bba6b3; font-size: .65rem; letter-spacing: .045em; font-weight: 600; }
    .oracle-terminal-meta strong { color: #fff0f5; font-size: .93rem; white-space: nowrap; }
    .oracle-terminal-overview { display: grid; grid-template-columns: minmax(0,1fr) minmax(0,1.2fr); border: 1px solid #492b3b; border-radius: 9px; overflow: hidden; background: #191019; }
    .oracle-call-block, .oracle-prob-block { padding: 9px 10px; display: flex; flex-direction: column; gap: 3px; min-width: 0; }
    .oracle-prob-block { border-left: 1px solid #492b3b; }
    .oracle-call-direction { color: #e2cbd6; font-size: clamp(.95rem, 3.5vw, 1.3rem); line-height: 1.15; overflow-wrap: anywhere; }
    .oracle-call-direction[data-side="YES"] { color: #57d8b3; }
    .oracle-call-direction[data-side="NO"] { color: #f87994; }
    .oracle-mini-detail { color: #c8afbe; font-size: .66rem; line-height: 1.25; overflow-wrap: anywhere; }
    .oracle-mini-detail:empty { display: none; }
    .oracle-prob-head { display: flex; align-items: center; flex-wrap: wrap; gap: 4px; justify-content: space-between; }
    .oracle-prob-head [data-summary="lean"] { font-size: .65rem; color: #e9b9ca; font-weight: 600; }
    .oracle-prob-numbers { display: flex; align-items: baseline; justify-content: space-between; gap: 3px; font-variant-numeric: tabular-nums; }
    .oracle-prob-numbers strong { font-size: clamp(.86rem, 3.3vw, 1.25rem); white-space: nowrap; }
    [data-summary="yes"] { color: #57d8b3; } [data-summary="no"] { color: #f87994; }
    .oracle-prob-track { height: 5px; border-radius: 5px; background: #6d3246; overflow: hidden; }
    .oracle-prob-track i { display: block; height: 100%; width: 0; background: #57d8b3; }
    .oracle-prob-track[data-available="false"] { background: #332a34; }
    .oracle-terminal-quotes { display: grid; grid-template-columns: 1fr 1fr .8fr; gap: 6px; }
    .oracle-terminal-quotes div { min-width: 0; display: flex; flex-direction: column; padding: 6px 8px; border-radius: 7px; background: #1b131c; }
    .oracle-terminal-quotes span { font-size: .65rem; color: #bba6b3; white-space: nowrap; }
    .oracle-terminal-quotes small { font-size: .58rem; color: #a491a1; }
    .oracle-terminal-quotes strong { font-size: .83rem; font-variant-numeric: tabular-nums; white-space: nowrap; }
    .oracle-terminal-signal-strip { display: flex; flex-wrap: wrap; gap: 5px 13px; font-size: .72rem; color: #ded0d9; }
    .oracle-terminal-signal-strip > div { min-width: 0; }
    .oracle-terminal-recent [data-summary="recent"] { margin-left: 4px; letter-spacing: 1px; }
    .oracle-reversal-detail { flex-basis: 100%; color: #ebcbd8; }
    .oracle-reversal-detail[hidden] { display: none; }
    .oracle-terminal-reason { flex-basis: 100%; color: #f0b9a3; }
    .oracle-terminal-reason:empty { display:none; }
    .is-contract .oracle-terminal-chart { height: clamp(270px, 42vh, 410px); }
    .is-contract.is-expanded .oracle-terminal-chart { flex: 1; height: auto; min-height: 0; }
    @media(max-width: 480px) {
      .oracle-terminal-shell { padding: 8px; }
      .oracle-terminal-controls button { min-height: 36px; padding: 5px 7px; }
      .is-contract .oracle-terminal-toolbar { gap: 5px; }
      .oracle-terminal-meta { gap: 9px; }
      .oracle-terminal-meta span { font-size: .57rem; }
      .oracle-terminal-meta strong { font-size: .84rem; }
      .oracle-call-block, .oracle-prob-block { padding: 7px; }
      .oracle-terminal-quotes div { padding: 5px; }
      .oracle-terminal-quotes strong { font-size: .76rem; }
      .is-contract .oracle-terminal-chart { height: clamp(215px, 32vh, 280px); }
      .is-contract.is-expanded .oracle-terminal-chart { height: auto; }
    }
    """ + PAPER_CSS.read_text(),
    js=PAPER_JS.read_text() + "\n" + JAVASCRIPT.read_text() + "\nexport default function(component) { void renderTerminal(component); }",
)


def live_chart(asset, candles, model, markers, limit, quote):
    data = chart_payload(candles, model, markers, limit)
    event = quote.get("event") or {}
    data.update(asset=asset, range=limit, price=quote.get("price"), status=quote["status"],
                trade_time=event.get("source"), received=event.get("received"))
    chart_component(key="oracle_terminal_chart", data=data)


def benchmark_chart(terms, ticks, marker_state=None, summary=None, now=None, overlays=None):
    # Preserve observed index values; the frontend renders them as a continuous area series
    # or aggregates observed ticks into explicitly labeled ten-second OHLC bars.
    opened = int(terms.opened.timestamp()) if hasattr(terms, "opened") else None
    last = ticks[-1] if ticks else None
    fresh = bool(last) and (now is None or now.timestamp() - 3 <= last["source_ms"] / 1000 <= last["received"] <= now.timestamp())
    from oracle_paper_settlement import CACHE
    state = st.session_state.get("oracle_kalshi_index_chart", {})
    pending = state.get("paper_pending", []) if hasattr(state, "get") else []
    results = CACHE.poll(pending) if summary is not None else {}
    samples = ticks
    if summary is not None and now is not None:
        # Periodic repair frames let new clients catch up. Ordinary frames
        # serialize only the overlapping tail.
        group = (terms.ticker, int(now.timestamp()) // 15)
        acknowledged = state.get("chart_ready") if hasattr(state, "get") else None
        if acknowledged == terms.ticker and st.session_state.get("oracle_chart_repair") == group:
            samples = ticks[-4:]
        elif ticks:
            st.session_state["oracle_chart_repair"] = group
    bars = {}
    for tick in samples:
        when, price = tick["source_ms"] // 1000, tick["price"]
        if opened is None or when >= opened:
            bars[when] = {"time": when, "open": price, "high": price, "low": price, "close": price}
    ordered = sorted(bars.values(), key=lambda bar: bar["time"])
    observed = {tick["source_ms"] // 1000 for tick in ticks} if marker_state else ()
    target = {"price": float(terms.target), "title": "Kalshi target", "id": terms.ticker}
    if summary is not None:
        st.session_state["oracle_chart_instrument"] = (terms.index, terms.precision, opened, target)
    chart_component(key="oracle_kalshi_index_chart", on_paper_pending_change=lambda: None,
                    on_chart_ready_change=lambda: None, data={
        "asset": terms.index, "range": 180, "bars": ordered, "contract_open_epoch": opened, "overlays": overlays or {},
        "chart_type": "index", "precision": terms.precision, "seconds_visible": True,
        "markers": markers_for_bars(marker_state, observed) if marker_state else [],
        "price": last["price"] if last else None, "status": "Live" if fresh else "Stale" if last else "Waiting",
        "received": last["received"] if last else None, "trade_time": last["source_ms"] / 1000 if last else None,
        "source_label": "Index", "summary": summary, "paper_results": results,
        "target": target,
    })


def waiting_chart(index):
    previous = st.session_state.get("oracle_chart_instrument")
    _, precision, opened, target = previous if previous and previous[0] == index else (index, 2, None, None)
    chart_component(key="oracle_kalshi_index_chart", on_paper_pending_change=lambda: None,
                    on_chart_ready_change=lambda: None, data={
        "asset": index, "range": 180, "bars": [], "markers": [], "chart_type": "index",
        "precision": precision, "seconds_visible": True, "contract_open_epoch": opened,
        "target": target, "status": "Awaiting contract metadata",
    })


def micro_chart(asset, ticker, snapshot):
    # Trades contribute OHLC. Both empty and unverified seconds stay whitespace.
    allowed = ("time", "open", "high", "low", "close")
    bars = [{key: value for key, value in row.items() if key in allowed} for row in snapshot["bars"]]
    chart_component(key="oracle_micro_candles", data={
        "asset": f"{asset}:{ticker}:micro", "range": 600, "bars": bars, "markers": [],
        "price": None, "status": "Observed executions", "seconds_visible": True,
    })
