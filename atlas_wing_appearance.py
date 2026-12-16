"""Browser-local Crimson Protocol appearance controls and winged Matrix intro."""

from pathlib import Path

import streamlit as st

ASSETS = Path(__file__).resolve().parent / "static" / "oracle"
appearance_component = st.components.v2.component(
    "atlas_wing_appearance",
    html=(ASSETS / "appearance.html").read_text(encoding="utf-8"),
    css=(ASSETS / "appearance.css").read_text(encoding="utf-8"),
    js=(ASSETS / "appearance.js").read_text(encoding="utf-8"),
    isolate_styles=False,
)


def appearance_panel():
    appearance_component(key="atlas_wing_appearance")
