"""A standalone one-hour paper replay for the Atlas dashboard."""
import math
import random
import time

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

START = 50.0
ENTRY = 10.0
FEE = 0.0005
SLIP = 0.0005


def demo_bars():
    rng = random.Random(47)
    price = 100.0
    bars = []
    for i in range(60):
        opening = price
        price *= 1 + .004 * math.sin((i + 4) / 5) + rng.uniform(-.004, .004)
        bars.append((f"{9 + (30+i)//60:02d}:{(30+i)%60:02d}", opening, price))
    return bars


@st.cache_data(ttl=900, show_spinner=False)
def historical_bars():
    import yfinance as yf

    frame = yf.Ticker("SPY").history(period="5d", interval="1m", prepost=False, timeout=8)
    if not frame.empty and frame.index.tz is not None:
        frame = frame.tz_convert("America/New_York").sort_index()
        today = pd.Timestamp.now(tz="America/New_York").date()
        for date, group in reversed(list(frame.groupby(frame.index.date))):
            if date >= today:
                continue
            hour = group.between_time("09:30", "10:29")
            prices = hour[["Open", "Close"]]
            if len(hour) == 60 and hour.index.is_unique and all(
                math.isfinite(x) and x > 0 for x in prices.to_numpy().flat
            ):
                return str(date), [(t.strftime("%H:%M"), float(o), float(c))
                                   for t, o, c in prices.itertuples()]
    raise ValueError("No complete opening hour available")


def simulate(bars):
    cash, shares, realized = START, 0., 0.
    closes, rows = [], []
    benchmark_qty = ENTRY / (bars[0][1] * (1 + SLIP) * (1 + FEE))
    for stamp, opening, close in bars:
        # Signals use completed bars. An order fills at the following open.
        action, reason = "Hold", "Collecting five completed bars"
        if len(closes) >= 5:
            rising = sum(closes[-3:])/3 > sum(closes[-5:])/5
            reason = "Short average above long average" if rising else "Short average at or below long average"
            if rising and not shares and cash >= ENTRY:
                shares = ENTRY / (opening * (1 + SLIP) * (1 + FEE))
                cash -= ENTRY
                action = "Buy"
            elif shares and not rising:
                proceeds = shares * opening * (1 - SLIP) * (1 - FEE)
                cash += proceeds
                realized += proceeds - ENTRY
                shares = 0.
                action = "Sell"
        closes.append(close)
        pnl = cash + shares * close - START
        rows.append(dict(minute=stamp, price=close, action=action, reason=reason,
                         pnl=pnl, realized=realized, open_pnl=pnl-realized,
                         benchmark=benchmark_qty*close-ENTRY))
    return rows


def replay_panel():
    st.subheader("Fast paper replay")
    st.caption("Watch a separate $50 practice account trade through one hour. Each second plays one market minute. Opening the replay starts the synthetic demo.")
    source = st.radio("Replay data", ["Synthetic demo", "Historical SPY"], horizontal=True)
    if source == "Historical SPY":
        try:
            day, bars = historical_bars()
        except Exception:
            st.warning("SPY minute data is unavailable. Select Synthetic demo to play immediately.")
            return
        label = f"SPY · {day} · New York time"
    else:
        bars = demo_bars()
        label = "Synthetic demo · generated prices"
    rows = simulate(bars)
    if st.session_state.get("atlas_replay_source") != label:
        st.session_state.atlas_replay_source = label
        st.session_state.atlas_replay_clock = (0, time.monotonic())

    @st.fragment(run_every="1s")
    def player():
        offset, start = st.session_state.atlas_replay_clock
        now = time.monotonic()
        idx = min(59, offset + (int(now-start) if start is not None else 0))
        finished = idx == 59
        left, right = st.columns(2)
        if left.button("Resume" if start is None else "Pause", disabled=finished):
            st.session_state.atlas_replay_clock = (idx, now if start is None else None)
            st.rerun(scope="app")
        if right.button("Replay from start"):
            st.session_state.atlas_replay_clock = (0, now)
            st.rerun(scope="app")
        visible = pd.DataFrame(rows[:idx+1])
        current = rows[idx]
        status = "Completed" if finished else ("Paused" if start is None else "Playing")
        st.caption(f"{label} · {status} · minute {idx+1}/60")
        a, b = st.columns(2)
        a.metric("Replay equity", f"${START+current['pnl']:.2f}", f"${current['pnl']:+.2f}")
        b.metric("Open position P&L", f"${current['open_pnl']:+.2f}")
        st.write(f"Realized P&L ${current['realized']:+.2f} · Buy and hold ${current['benchmark']:+.2f}")
        fig = go.Figure()
        for column, name, color in [("pnl","Paper strategy","#ff607d"),("benchmark","Buy and hold","#9db7cf")]:
            fig.add_scatter(x=visible.minute, y=visible[column], name=name, line=dict(color=color))
        trades = visible[visible.action != "Hold"]
        for side, color, symbol in [("Buy","#58d8b2","triangle-up"),("Sell","#ffad70","triangle-down")]:
            marks = trades[trades.action == side]
            fig.add_scatter(x=marks.minute, y=marks.pnl, name=side, mode="markers",
                            marker=dict(color=color,symbol=symbol,size=10))
        fig.update_layout(height=300, margin=dict(l=8,r=8,t=12,b=8), yaxis_title="Paper P&L ($)",
                          legend=dict(orientation="h"), xaxis=dict(type="category",nticks=6))
        st.plotly_chart(fig, use_container_width=True, key="atlas_replay_plot")
        st.write(f"{current['minute']} · {current['action']} · {current['reason']} · Price ${current['price']:.2f}")
        if not trades.empty:
            st.dataframe(trades[["minute","action","reason","realized"]].iloc[::-1], hide_index=True)
        st.caption("Replay rules use 3- and 5-minute averages and $10 entries. Orders fill at the next minute’s open with 0.05% fees and 0.05% slippage per side. Open positions use the closing price. Buy and hold invests the same $10 at the first open.")
    player()
