"""Read-only Oracle Prime research panels."""

import streamlit as st

from oracle_prime import LAYERS, probability_motion


def prime_panel(terms, estimate):
    snapshot = estimate.get("prime")
    if snapshot is None:
        return
    models = snapshot["independent_models"]
    structure = snapshot["structure"]
    p = estimate.get("probability_yes")
    state = st.session_state.get("oracle_prime_pulse", {})
    motion_label = None
    if p is not None:
        points = state.get("points", []) if state.get("ticker") == terms.ticker else []
        stamp = estimate["source_ms"] / 1000
        if not points or points[-1][0] < stamp:
            points = [*points[-2:], (stamp, p)]
            st.session_state["oracle_prime_pulse"] = {"ticker": terms.ticker, "points": points}
        motion = probability_motion(points)
        if motion:
            velocity, acceleration = motion
            label = f"Probability movement {100 * velocity:+.2f} percentage points per second"
            if acceleration is not None:
                label += f" · acceleration {100 * acceleration:+.2f} points/s²"
            motion_label = label
    status = (
        "Official reference model available" if p is not None else "Waiting for eligible reference inputs",
        "Completed index bars available" if structure else "Waiting for contiguous completed index bars",
        f"{len(snapshot['flow_factors'])} measured market factors",
        "Recent probability observations" if p is not None else "Waiting for probabilities",
        "Cross-exchange confirmation unavailable in this view",
        "Robust return score available" if snapshot["robust_return_score"] is not None else "Waiting for usable return history",
        "Independent estimate compared with fresh market midpoint" if snapshot["market_comparison"] else "Verified terms available",
        "Independent simulations available" if len(models) > 1 else "Waiting for simulation inputs",
        "Versioned snapshots use the existing research recording settings",
        "Offline chronological evaluation available",
    )
    with st.expander("Oracle Intelligence"):
        if motion_label:
            st.caption(motion_label)
        for layer, description in zip(LAYERS, status):
            st.caption(f"{layer} · {description}")
        if snapshot["model_disagreement"] is not None:
            st.caption(f"Independent model spread {100 * snapshot['model_disagreement']:.2f} percentage points")
    with st.expander("What Oracle sees"):
        for frame, reading in structure.items():
            st.write(f"{frame}s index bars · {reading['event']} · Support {reading['support']:,.4f} · "
                     f"Resistance {reading['resistance']:,.4f} · Slope {reading['trend_per_bar']:+.4f} per bar")
            st.caption(" · ".join(filter(None, (reading["candle_shape"], reading["rsi_divergence"]))))
        if not structure:
            st.caption("Waiting for a continuous block of completed index bars.")
        if snapshot["robust_return_score"] is not None:
            st.caption(f"Latest five-second index move · robust score {snapshot['robust_return_score']:+.2f}")
        st.caption("These chart observations use official index prices. Volume confirmation requires separate trade data.")
