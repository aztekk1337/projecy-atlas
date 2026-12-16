"""Atlas FOMO Radar: read-only worker monitor and isolated tab simulations."""

from datetime import datetime
from html import escape

import streamlit as st

import atlas_fomo as radar
import atlas_fomo_learning as learning
import atlas_fomo_worker as background
import bloodhunt_engine as paper
from oracle_storage import temporary_file_mode, temporary_oracle_directory
from pathlib import Path
from market_dashboard import setting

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


@st.cache_resource(show_spinner=False)
def _feed():
    return background.PoolFeed()


def public_scan():
    return _feed().scan()


@st.cache_resource(show_spinner=False, on_release=lambda runner: runner.stop.set())
def _worker():
    # Read Streamlit settings on the script thread, not in the worker.
    return background.Worker(background.Checkpoint(setting), _feed(), background.auto_enabled(setting),
                             background.adaptive_enabled(setting)).start()


@st.cache_resource(show_spinner=False, on_release=lambda runner: runner.stop.set())
def _file_worker(_old):
    # The Oracle scratch volume is writable on embedded hosted installs.
    root = Path(temporary_oracle_directory(setting)) / "fomo-recovered"
    store = background.recover_local_checkpoint(_old, root)
    return background.Worker(store, _feed(), background.auto_enabled(setting),
                             background.adaptive_enabled(setting)).start("atlas-fomo-files")


def embedded_worker():
    old = _worker()
    if not temporary_file_mode(setting):
        return old, False
    _, failed = old.snapshot()
    if getattr(old.store, "mode", None) == "json" and not failed:
        return old, False
    if getattr(old.store, "dsn", None):
        return old, True
    old.stop.set()
    thread = getattr(old, "thread", None)
    # Older releases don't retain their Thread handle. Other retained workers
    # can share the supervisor name, so don't block on unrelated threads.
    # Recovery always writes a different file from the legacy worker.
    if thread is not None and thread.is_alive():
        return old, True
    try:
        return _file_worker(old), False
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"FOMO file recovery paused: {type(exc).__name__}", flush=True)
        return old, True


@st.cache_data(ttl=15, show_spinner=False)
def external_snapshot():
    store = background.Checkpoint(setting)
    try:
        return store.load(read_only=True)[1], False, store.label
    except Exception:
        return None, True, store.label


def worker_snapshot(mode):
    if mode == "external":
        return external_snapshot()
    worker, switching = embedded_worker()
    state, failed = worker.snapshot()
    return state, failed or switching, worker.store.label


def pct(value):
    return "—" if value is None else f"{value:+.1f}%"


def burst(p):
    return "—" if p["burst"] is None else f'{p["burst"]:.1f}×'


def display_radar(state):
    rows = state["rows"]
    summary = (("Pools scanned", len(rows)), ("DEX checks", state["checked"]), ("Matched", state["passed"]))
    board = '<div class="fomo-board"><div class="fomo-stats">' + "".join(
        f"<div><small>{label}</small><strong>{count}</strong></div>" for label, count in summary) + "</div>"
    realized = state["cash"] + sum(p["cost"] for p in state["positions"].values()) - paper.START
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
        st.text(f"{p['name']}  ·  ${p['cost']:.2f} open  ·  {learning.LABELS.get(p.get('profile', 'baseline'), 'Baseline')}  ·  {status}")
    st.dataframe([{"Trade": t["side"], "Pool": t["name"], "Reason": t.get("reason", "Volume burst"),
                   "Horizon": learning.LABELS.get(t.get("profile", "baseline"), "Baseline"),
                   "USD": round(t["amount"], 2),
                   "P&L ($)": round(t["pnl"], 2) if t["pnl"] is not None else None,
                   "Reference ($)": t["price"], "UTC": t["time"][:19].replace("T", " "), "Pair": t["id"]}
                  for t in reversed(state["history"][-50:])], hide_index=True)


def tab_account():
    state = st.session_state.setdefault("fomo_session", paper.fresh())
    armed = st.toggle("Auto paper snipe · $5 each", key="fomo_auto", value=False,
                      help="Opens up to two simulated positions. Switch off to stop new entries, not exit checks.")
    adaptive = st.toggle("Learn short vs. longer holds", key="fomo_adaptive", value=False,
                         help="Paper only. Compares exit rules on matched observations before changing entries.")
    if not background.seconds_left(state, radar.utc_now()):
        with st.spinner("Scanning Solana pools and checking DEX quotes…"):
            pools, errors = public_scan()
            radar.cycle(state, pools, errors, armed=armed, adaptive=adaptive)
    last = datetime.fromisoformat(state["last_scan"])
    remaining = int(background.seconds_left(state, radar.utc_now()))
    mode = "Armed" if armed else "Entries off"
    st.caption(f"{mode} · {last:%H:%M:%S} UTC · Next scan in ~{remaining}s")
    st.caption("Separate tab account. Checks pause when you leave this view. Session resets clear this balance.")
    return state


def monitor(mode):
    state, failed, storage = worker_snapshot(mode)
    if failed:
        st.warning("Background update failed or is recovering. The last saved paper account is shown; no replacement balance was created. Use This tab for a separate simulation.")
    if not state or not state["last_scan"]:
        if not failed:
            st.info("Waiting for the first background scan…" if mode == "external"
                    else "Starting the background scan…")
        return None
    last = datetime.fromisoformat(state["last_scan"])
    now = radar.utc_now()
    age = (now - last).total_seconds()
    if failed or not 0 <= age <= radar.INTERVAL * 2:
        st.warning(f"Last saved scan: {last:%b %d, %H:%M:%S} UTC. Scans and exits may be paused.")
    else:
        status = "Auto paper · $5 per entry" if state["armed"] else "New entries off"
        st.caption(f"{status} · Scan #{state['scans']:,} · {last:%H:%M:%S} UTC")
    note = ("Runs on a separate worker." if mode == "external" else
            "Runs with your tab closed, but pauses if Streamlit sleeps.")
    st.caption(f"Shared paper account · {storage}. {note}")
    return state


def render_learning(state):
    lab = state.get("horizon_lab")
    if not lab:
        return
    with st.expander("Paper learner · short vs. longer holds", expanded=True):
        st.caption(f"{len(lab['rows'])} matched outcomes · {len(lab['pending'])} open comparisons · "
                   f"{lab['gaps']} excluded for quote gaps.")
        if not state.get("adaptive"):
            st.caption("Learning paused. Open paper trades retain their original exit rules.")
            return
        now = radar.utc_now()
        for group in ("early pool", "deeper pool"):
            profile, reason = learning.choose(lab, group, now)
            st.text(f"{group.capitalize()}: {learning.LABELS[profile]}. {reason}.")
        st.caption("This is forward paper research, not measured live fill quality or a profit forecast.")


@st.fragment(run_every="5s")
def fomo_panel():
    st.subheader("FOMO Radar")
    st.caption("Solana · New, trending & PumpSwap pools · Paper only")
    mode = setting("ATLAS_FOMO_MODE", "embedded").lower()
    tab = mode not in ("embedded", "external")
    if not tab:
        tab = st.radio("Paper account", ["Background", "This tab"], horizontal=True,
                       label_visibility="collapsed", key="fomo_account") == "This tab"
    state = tab_account() if tab else monitor(mode)
    if not state:
        return
    display_radar(state)
    account(state)
    render_learning(state)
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
        st.write("Each account starts with $50 virtual cash, one entry per mint, two positions max. "
                 "Simulated exits at −10%, +20% or 6 hours use available quotes with 0.5% fee and "
                 "2% slippage per side. Gaps can miss exits. No wallet or real orders.")
        if not tab:
            st.write("Background is a shared simulation. Only the host can change its entry settings. "
                     "This tab uses a different balance and never changes the background account.")
