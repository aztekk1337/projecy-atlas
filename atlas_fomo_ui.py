"""Atlas FOMO Radar: shared public pool data, session-only paper positions."""

from datetime import datetime
from html import escape

import streamlit as st

import atlas_fomo as radar
import bloodhunt_engine as paper

CSS = """
<style>
.fomo-board {font: 500 .9rem/1.4 system-ui; font-variant-numeric:tabular-nums; color:#fff0f5;
    background:linear-gradient(115deg,#210e18,#110b12); border:1px solid #592939;border-radius:10px}
.fomo-board small {color:#d7b3c3; font-size:.76rem; font-weight:500}
.fomo-stats {display:grid;grid-template-columns:repeat(3,minmax(0,1fr));padding:12px}
.fomo-stats strong {display:block;font-size:clamp(1rem,4.8vw,1.45rem)}
.fomo-wallet {display:flex;justify-content:space-between;gap:4px 12px;flex-wrap:wrap;
    padding:9px 12px;border-top:1px solid #582c3d;background:#310f20;font-size:.8rem}
.fomo-wallet strong {color:#ffc2d4}
.fomo-row {padding:12px;border-top:1px solid #48212e; display:grid;
    grid-template-columns:minmax(0,1fr) auto;gap:4px 12px; align-items:center}
.fomo-row b {overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.fomo-row span,.fomo-row small:last-child {text-align:right}
.fomo-row .up {color:#70e1bb}.fomo-row .down {color:#ff8098}
@media(max-width:470px){.fomo-row{font-size:.84rem}.fomo-row small{font-size:.72rem}}
</style>
"""


@st.cache_resource
def _watch():
    return []  # Public addresses only; updated in the single-flight cache fill below.


@st.cache_data(ttl=45, show_spinner=False)
def public_scan():
    watch = _watch()
    pools, errors = radar.discover(watch)
    if pools:
        watch[:] = radar.watch_next(pools)
    return pools, errors


def pct(value):
    return "—" if value is None else f"{value:+.1f}%"


def burst(p):
    return "—" if p["burst"] is None else f'{p["burst"]:.1f}×'


def display_radar(state):
    rows = state["rows"]
    summary = (("Pools scanned", len(rows)), ("DEX checks", state["checked"]), ("Matched", state["passed"]))
    board = '<div class="fomo-board"><div class="fomo-stats">' + "".join(
        f"<div><small>{label}</small><strong>{count}</strong></div>" for label, count in summary) + "</div>"
    realized = sum(t["pnl"] for t in state["history"] if t["side"] == "SELL")
    board += f"""<div class="fomo-wallet">
        <div>Cash <strong>${state['cash']:.2f}</strong></div>
        <div>Open <strong>{len(state['positions'])}/{paper.MAX_POSITIONS}</strong></div>
        <div>Realized <strong>${realized:+.2f}</strong></div></div>"""
    for p in [p for p in rows if p["pump"]][:5]:
        tone = "up" if (p["move"] or 0) > 0 else "down" if p["move"] else ""
        share = "—" if p["share"] is None else f'{p["share"]:.0%}'
        highlight = "up" if p["reason"] in ("Paper entry", "Confirmed") else ""
        board += f"""<div class="fomo-row">
          <b>{escape(p['name'])}</b><span class="{tone}">{pct(p['move'])} · 5m</span>
          <small>{burst(p)} volume · {share} buys</small><small class="{highlight}">{p['reason']}</small>
        </div>"""
    st.html(CSS + board + "</div>")
    if state["errors"]:
        st.warning("Discovery incomplete · " + " · ".join(state["errors"]))
    if not any(p["pump"] for p in rows):
        st.caption("No matching Pump pools in this scan.")
    if rows:
        with st.expander("All pools & screening reasons"):
            st.dataframe([{"Pool": p["name"], "Result": p["reason"], "5m": pct(p["move"]),
                           "Price ($)": p["price"],
                           "Burst": burst(p), "Buys 5m": p["b5"], "Sells 5m": p["s5"],
                           "Volume 5m ($)": p["v5"], "Liquidity ($)": p["liquidity"],
                           "Age (min)": int(p["age_minutes"]), "Source": p["source"],
                           "Fetched UTC": p["observed"][11:19], "Mint": p["token"], "Pair": p["address"]}
                          for p in rows], hide_index=True)


def account(state):
    if not state["history"]:
        return
    st.markdown("#### Paper trades")
    for p in state["positions"].values():
        net = p["quantity"] * p["last_price"] * (1 - paper.SLIPPAGE) * (1 - paper.FEE)
        marked = p["marked"] and radar.recent({"observed": p["last_quote_at"]}, radar.utc_now(), 90)
        status = f"Est. P&L ${net - p['cost']:+.2f}" if marked else "Exit unverified · value unknown"
        st.text(f"{p['name']}  ·  ${p['cost']:.2f} open  ·  {status}")
    st.dataframe([{"Trade": t["side"], "Pool": t["name"], "Reason": t.get("reason", "Volume burst"),
                   "USD": round(t["amount"], 2),
                   "P&L ($)": round(t["pnl"], 2) if t["pnl"] is not None else None,
                   "Reference ($)": t["price"], "UTC": t["time"][11:19], "Pair": t["id"]}
                  for t in reversed(state["history"][-50:])], hide_index=True)


@st.fragment(run_every="5s")
def fomo_panel():
    state = st.session_state.setdefault("fomo_session", paper.fresh())
    st.subheader("FOMO Radar")
    st.caption("Solana · New, trending & PumpSwap pools · Paper only")
    armed = st.toggle("Auto paper snipe · $5 each", key="fomo_auto", value=False,
                      help="Opens up to two simulated positions. Switch off to stop new entries, not exit checks.")
    if not state["last_scan"] or (radar.utc_now() - datetime.fromisoformat(state["last_scan"])).total_seconds() >= radar.INTERVAL:
        with st.spinner("Scanning Solana pools and checking DEX quotes…"):
            pools, errors = public_scan()
            radar.cycle(state, pools, errors, armed=armed)
    last = datetime.fromisoformat(state["last_scan"])
    remaining = max(0, radar.INTERVAL - int((radar.utc_now() - last).total_seconds()))
    mode = "Armed" if armed else "Entries off"
    st.caption(f"{mode} · {last:%H:%M:%S} UTC · Next scan in ~{remaining}s")
    display_radar(state)
    account(state)
    with st.expander("Recent scans"):
        st.dataframe(state["activity"], hide_index=True)
    with st.expander("How the radar works"):
        st.write("GeckoTerminal samples Solana pools and revisits up to 30 young pairs. "
                 "Pump venues or mints ending in pump are clues, not proof a token is a memecoin.")
        st.write(r"At least 10 min old, \$50k liquidity, \$10k hourly volume, \$2.5k in 5 min. "
                 "The last 5 min must show a 2–25% rise, 10+ buys, 3+ sells, 60%+ buys by count "
                 "and twice the prior volume rate (up to 55 min).")
        st.write("DEX Screener cross-checks up to four distinct mints by burst, including the exact pair, "
                 "base token, price, recent sells and liquidity. Data may lag. This is not a contract audit "
                 "or a guarantee that a token can be sold.")
        st.write("Session only: $50 virtual cash, one entry per mint, two positions max. "
                 "Simulated exits at −10%, +20% or 6 hours use available quotes with 0.5% fee and "
                 "2% slippage per side. Gaps can miss exits. No wallet or real orders.")
    st.caption("Scans and exit checks run only while this view is open. Session resets clear the wallet.")
