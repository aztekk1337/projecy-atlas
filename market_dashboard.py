"""Compact Oracle and Kalshi market cards."""

from datetime import datetime, timezone
from html import escape
import os
import time

import streamlit as st

from live_data import timestamp, probability
from live_ui import server_opt_in
from market_streams import CoinbaseStream, KalshiStream


def setting(name):
    value = os.environ.get(name)
    if value is None:
        try:
            value = st.secrets.get(name)
        except (FileNotFoundError, KeyError):
            return None
    return value.strip() if isinstance(value, str) and value.strip() else None


@st.cache_resource
def coinbase_connection():
    return CoinbaseStream().start()


@st.cache_resource
def kalshi_connection(key_id, pem):
    return KalshiStream(key_id, pem.replace("\\n", "\n")).start()


def exchange_quote(asset):
    if server_opt_in("ATLAS_COINBASE_AUTHORIZED"):
        stream = coinbase_connection()
        return {**stream.view(asset), "latency": stream.latency(asset)}
    return {"status": "Disabled", "price": None, "event": None}


def contract_quote(asset):
    if not server_opt_in("ATLAS_KALSHI_AUTHORIZED"):
        return {"status": "Disabled", "error": "Market data authorization required."}
    key_id, pem = setting("ATLAS_KALSHI_KEY_ID"), setting("ATLAS_KALSHI_PRIVATE_KEY")
    if not key_id or not pem:
        return {"status": "Disconnected", "error": "Kalshi market data credentials are missing."}
    try:
        stream = kalshi_connection(key_id, pem)
        return {**stream.view(asset), "latency": stream.latency(asset)}
    except (ValueError, TypeError):
        return {"status": "Disconnected", "error": "Kalshi signing key could not be loaded."}


def timing(quote):
    item = quote.get("event")
    if not item:
        return quote.get("error", "")
    received, source = item["received"], item["source"]
    when = datetime.fromtimestamp(received, timezone.utc).strftime("%H:%M:%S UTC")
    delta = received - source if source is not None else None
    latency = f" · {delta * 1000:,.0f} ms exchange → server" if delta is not None and delta >= 0 else ""
    return f"Received {when}{latency}"


def countdown(target, now):
    at = timestamp(target)
    if at is None:
        return "—"
    seconds = max(0, int(at.timestamp() - now + .999))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def usd(value):
    if value is None:
        return "—"
    return f"${value:,.2f}" if value >= 10 else f"${value:,.4f}"


def cents(value):
    return "—" if value is None else f"{100 * value:.1f}¢"


CARDS_CSS = """
<style>
.oracle-cards{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.oracle-card{min-width:0;padding:11px;background:#160c12;border:1px solid #623043;border-radius:8px}
.oracle-card h3{font:700 .73rem system-ui;letter-spacing:.05em;margin:0;color:#eac3cd}
.oracle-card p{font-size:.74rem;margin:4px 0;overflow-wrap:anywhere;color:#dfc0cb}
.oracle-direction{margin:3px 0;font:800 clamp(1.24rem,5vw,2rem) Georgia,serif}
.oracle-up{color:#68e6bb}.oracle-down{color:#ff778d}
.oracle-card progress{width:100%;height:8px;accent-color:#e35678;display:block;margin:7px 0}
.oracle-quote{display:grid;grid-template-columns:1fr 1fr;gap:3px 6px}
.oracle-quote div{font-size:.69rem;color:#e1bbca;overflow-wrap:anywhere}
.oracle-quote strong{display:block;font-size:.9rem;color:#fff0f4;font-variant-numeric:tabular-nums}
</style>
"""


def render_quotes(asset, model, exchange, kalshi, problem):
    now = time.time()
    if model:
        p = model["p_up"]
        up = p >= .5
        direction = "▲ UP" if up else "▼ NOT UP"
        direction_class = "oracle-up" if up else "oracle-down"
        recording = "" if model.get("recorded", True) else "<p>Unrecorded forecast</p>"
        forecast = (f'<div class="oracle-direction {direction_class}">{direction}</div>'
                    f'<progress max="1" value="{p}" aria-label="Probability of price rising"></progress>'
                    f'<p>UP {p:.1%} · Confidence {max(p, 1-p):.1%}</p>'
                    f'<p>Target {usd(model["predicted_usd"])} · {countdown(model["target"], now)}</p>'
                    f"{recording}")
    else:
        forecast = f'<p>{escape(problem)}</p>'
    exchange_status = exchange["status"]
    price = exchange["price"] if exchange_status in ("Live", "Delayed") else None
    contract = kalshi.get("contract") or {}
    status = kalshi["status"]
    show_prices = status in ("Live", "Delayed")
    quotes = "".join(f'<div>{label}<strong>{cents(kalshi.get(field) if show_prices else None)}</strong></div>'
                     for label, field in (("YES bid", "yes_bid"), ("YES ask", "yes_ask"),
                                          ("NO bid", "no_bid"), ("NO ask", "no_ask")))
    st.html(f"""{CARDS_CSS}
<div class="oracle-cards">
  <section class="oracle-card" aria-label="Oracle forecast">
    <h3>ORACLE · {escape(asset)}-USD</h3>
    {forecast}
    <p><strong>{usd(price)}</strong> · Coinbase {escape(exchange_status.lower())}</p>
    <p>{escape(timing(exchange))}</p>
  </section>
  <section class="oracle-card" aria-label="Kalshi contract quotes">
    <h3>KALSHI · {escape(status.upper())}</h3>
    <p>{escape(contract.get("ticker", ""))} · {countdown(contract.get("close"), now)}</p>
    <div class="oracle-quote">{quotes}</div>
    <p>{escape(timing(kalshi))}</p>
  </section>
</div>""")
    if model:
        with st.expander("Oracle forecast details"):
            st.write(f"Model {model['version']} · Reference {usd(model['reference'])}")
            st.caption("Direction of the Coinbase USD close 15 minutes after the reference close.")
    if contract:
        with st.expander("Kalshi contract details"):
            st.write(contract["title"])
            if contract.get("floor_strike") is not None:
                st.write(f"Reported floor strike {usd(contract['floor_strike'])}")
            trade = kalshi.get("trade")
            if trade and status in ("Live", "Delayed"):
                st.write(f"Most recent YES trade {cents(probability(trade['value'].get('yes_price_dollars')))}")
            for key in ("rules", "secondary_rules"):
                if contract.get(key):
                    st.text(contract[key])
            st.caption("Kalshi quotes apply to the exchange contract and its settlement rules.")
            st.markdown("[Official Kalshi markets](https://kalshi.com/markets)")


@st.fragment(run_every="1s")
def market_context(asset):
    quote = exchange_quote(asset)
    if quote["status"] != "Disabled":
        price = quote["price"] if quote["status"] in ("Live", "Delayed") else None
        st.caption(f"Coinbase {asset}-USD · {usd(price)} · {quote['status']}. "
                   "Reference only. BLOODHUNT uses its on-chain pool feeds.")
