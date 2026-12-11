"""Separate spot and binary-contract volume observations."""

import pandas as pd
import streamlit as st

from live_ui import server_opt_in
from market_dashboard import coinbase_connection, kraken_trade_connection


def leviathan_panel(asset, quote, now):
    if not server_opt_in("ATLAS_LEVIATHAN_SHADOW"):
        return
    at = now.timestamp()
    with st.expander("Volume & Whale Intelligence"):
        st.caption("Shadow research · Observed large prints · No forecast weight")
        sources = {"Kalshi": quote.get("leviathan")}
        if server_opt_in("ATLAS_COINBASE_AUTHORIZED"):
            sources["Coinbase"] = coinbase_connection().volume_view(asset, at)
        if server_opt_in("ATLAS_KRAKEN_AUTHORIZED"):
            sources["Kraken"] = kraken_trade_connection().volume_view(asset, at)
        rows, prints, profiles = [], [], []
        for source, snapshot in sources.items():
            if not snapshot or not 0 <= at - snapshot["source"] <= 3:
                st.caption(f"{source} · No fresh executed trade")
                continue
            st.caption(f"{source} · {at - snapshot['source']:.2f}s source age · "
                       f"{snapshot['large_count']} large prints in 15s")
            block = snapshot["windows"]
            for seconds, reading in block.items():
                rows.append({"Exchange": source, "Unit": snapshot["unit"], "Window (s)": int(seconds),
                             **reading})
            if reading := block.get("5"):
                pressure = reading["imbalance"]
                if pressure is not None:
                    side = ("YES" if pressure > 0 else "NO") if source == "Kalshi" else ("buy" if pressure > 0 else "sell")
                    bias = "balanced" if pressure == 0 else f"{side} pressure"
                    st.caption(f"{source} · 5s {bias} · {abs(pressure):.0%} imbalance")
                if snapshot["relative_5s"] is not None:
                    st.caption(f"{source} · Relative volume {snapshot['relative_5s']:.2f}× prior 5s")
            if snapshot["acceleration_5s"] is not None:
                st.caption(f"{source} · Volume rate change {snapshot['acceleration_5s']:+,.2f} {snapshot['unit']}/s")
            if snapshot.get("exhaustion"):
                st.caption(f"{source} · {snapshot['exhaustion']} · Heuristic")
            if profile := snapshot.get("profile"):
                profiles.extend({"Exchange": source, "Unit": snapshot["unit"],
                                 "Observed seconds": round(snapshot["profile_coverage_seconds"], 1),
                                 **item} for item in profile["bins"])
            if snapshot["absorption"]:
                st.caption(f"{source} · {snapshot['absorption']} · Heuristic")
            if snapshot["divergence"]:
                st.caption(f"{source} · Price and executed volume delta diverge over 5s")
            if depth := snapshot.get("liquidity"):
                if depth["depth_fraction_change"] is not None:
                    st.caption(f"Kalshi · Displayed depth {depth['depth_fraction_change']:+.1%} · "
                               f"Spread change {depth['spread_change'] * 100:+.1f}¢")
            for trade in snapshot["large"]:
                prints.append({"Exchange": source,
                               "Aggressor": ("YES" if trade["side"] > 0 else "NO") if source == "Kalshi"
                               else ("buy" if trade["side"] > 0 else "sell"),
                               "Quantity": trade["quantity"], "USD notional": trade["notional"],
                               "Source UTC": pd.Timestamp(trade["source"], unit="s", tz="UTC")})
        spot = [sources[k]["windows"].get("5", {}).get("imbalance") for k in ("Coinbase", "Kraken")
                if sources.get(k)]
        if len(spot) == 2 and all(p is not None and p != 0 for p in spot):
            st.caption("Coinbase and Kraken · Five-second pressure " + ("agrees" if spot[0] * spot[1] > 0 else "differs"))
        if rows:
            st.dataframe(pd.DataFrame(rows), hide_index=True)
        if profiles:
            st.caption("Recent executed volume by price band · Up to 12 busiest bands per exchange")
            st.dataframe(pd.DataFrame(profiles), hide_index=True)
        if prints:
            st.caption("Recent prints above the prior observed 99th percentile")
            st.dataframe(pd.DataFrame(prints), hide_index=True)
