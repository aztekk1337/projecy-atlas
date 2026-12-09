"""Atlas production entry point for the read-only Oracle scanner."""

import streamlit as st

from atlas_mobile import apply_mobile_styles
from oracle_ui import oracle_panel

st.set_page_config(page_title="ORACLE SCANNER — Crimson Protocol", page_icon="🦇", layout="wide")
st.html("""
<style>
.stApp {
    background: radial-gradient(ellipse at 85% 12%, #400911 0%, transparent 38%),
                radial-gradient(ellipse at 5% 65%, #20040a 0%, transparent 42%), #070509;
    color: #f3e7e9;
}
.block-container {max-width: 1080px; padding-top: 2rem;}
[data-testid="stHeader"] {background: transparent;}
[data-testid="stMetric"] {
    background: linear-gradient(140deg, #1e1017, #130a10);
    border: 1px solid #50222c;
    border-radius: 6px;
    padding: 12px;
}
</style>
""")
apply_mobile_styles()
oracle_panel()
