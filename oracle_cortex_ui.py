"""Opt-in Cortex research. Neither views nor analog results drive the forecast."""

import json
import logging
from pathlib import Path

import pandas as pd
import streamlit as st

from market_dashboard import setting
from oracle_cortex import observe, phantom
from oracle_cortex_recall import EVENT, MAX_EXAMPLES, features
from oracle_cortex_research import RecallExample, recall_flip
from oracle_reversal import HORIZONS


@st.cache_data(ttl=120, show_spinner=False, max_entries=4)
def load_index(path, asset):
    try:
        with Path(path).open("rb") as stream:
            raw = stream.read(8_000_001)
        if len(raw) > 8_000_000:
            return []
        payload = json.loads(raw)
        if payload.get("kind") == "cortex-recall-v1" and payload.get("asset") == asset:
            return [RecallExample(**row) for row in payload["examples"][-MAX_EXAMPLES:]]
    except (OSError, ValueError, AttributeError, TypeError, KeyError):
        pass
    return []


def cortex_panel(terms, estimate, reading, now):
    if str(setting("ATLAS_CORTEX_SHADOW", "")).lower() != "true":
        return
    try:
        research = observe(terms, estimate, st.session_state["oracle_reversal_radar"], now)
    except (ArithmeticError, TypeError, KeyError, ValueError) as exc:
        logging.getLogger(__name__).warning("Cortex observation unavailable: %s", type(exc).__name__)
        return
    st.caption("Cortex · Shadow research")
    with st.expander("What Oracle anticipates"):
        st.write(research["quality"])
        if not terms or estimate.get("probability_yes") is None:
            return
        st.caption("Contract phase · " + research["phase"])
        for window, stats in research["motion"].items():
            st.caption(f"{window}s YES odds velocity · {100 * stats['velocity']:+.2f} points/s")
        if signals := research.get("microflow"):
            st.caption(f"Executed micro-candles · Streak {signals['streak']:+d} · "
                       f"Body acceleration {signals['body_acceleration']:+.4g}")
        path = research["path"]
        st.caption(f"Conditional index shift to 45% YES {path['shift_to_45_yes']:+,.4f} USD · "
                   f"to 55% YES {path['shift_to_55_yes']:+,.4f} USD")
        key = "atlas_cortex_snapshot"
        previous = st.session_state.get(key, {})
        active = previous if previous.get("ticker") == terms.ticker else {}
        at = now.timestamp()
        if st.button("Run bounded Cortex comparison", key="oracle_cortex_compare",
                     disabled=at - active.get("at", float("-inf")) < 20):
            analogs = []
            location = setting("ATLAS_CORTEX_RECALL_DIR")
            measured = features(reading)
            p = reading["probability_yes"]
            side = "YES" if p >= .55 else "NO" if p <= .45 else None
            if location and measured and side:
                examples = load_index(Path(location) / f"{terms.asset}.json", terms.asset)
                for horizon in HORIZONS:
                    if horizon < research["seconds_remaining"]:
                        match = recall_flip(examples, contract=terms.ticker, asset=terms.asset,
                                            model=estimate["model"], event_definition=EVENT, side=side,
                                            horizon=horizon, seconds_remaining=research["seconds_remaining"],
                                            asof=at, features=measured)
                        if match:
                            analogs.append(match)
            try:
                alternatives = phantom(terms, estimate)
            except (ArithmeticError, KeyError, TypeError, ValueError):
                alternatives = {}
            active = {"ticker": terms.ticker, "at": at, "analogs": analogs, "alternatives": alternatives}
            st.session_state[key] = active
        if active and 0 <= at - active["at"] <= 60:
            st.caption(f"Research snapshot · {int(at - active['at'])}s ago")
            if active["analogs"]:
                st.caption("Historical sustained forecast-flip frequencies · Uncalibrated")
                st.dataframe(pd.DataFrame(active["analogs"])[["horizon_seconds", "matched_contracts", "flip_frequency"]],
                             hide_index=True)
            else:
                st.caption("No comparable licensed history met the Recall minimum.")
            if active["alternatives"]:
                st.caption("Hypothetical settlement and grid-touch frequencies · Fixed stress assumptions")
                st.dataframe(pd.DataFrame.from_dict(active["alternatives"], orient="index"))
        st.caption("Validated forward reversal probabilities are unavailable.")
    with st.expander("What could cause Oracle to be wrong"):
        if research["disagreement"] is not None:
            st.caption(f"Independent model spread · {100 * research['disagreement']:.2f} percentage points")
        if research["volatility_ratio"] is not None:
            st.caption(f"Short-to-medium realized volatility ratio · {research['volatility_ratio']:.2f}")
        st.write("New volatility, an unexpected price jump, or a change in the official averaging window can alter the estimate.")
        st.caption("Cross-exchange confirmation and calibrated reliability scores are unavailable in this panel.")
