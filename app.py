"""Atlas production entry point for the read-only Oracle scanner."""

from importlib import import_module, reload
import os
from pathlib import Path
import re
import subprocess

import streamlit as st

from atlas_wing_appearance import appearance_panel
from atlas_mobile import apply_mobile_styles
from oracle_hosted_recovery import _contract_ui_lock, refresh_contract_ui
from oracle_feed_live_upgrade import enable_ordered_reference_recovery
from oracle_ui import oracle_panel
from market_dashboard import setting
from oracle_storage import temporary_file_mode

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
appearance_panel()
# This hosted release uses a temporary file ledger unless explicitly overridden.
# Other entry points and externally managed deployments retain their storage.
st.session_state["_atlas_hosted_file_default"] = True
if temporary_file_mode(setting):
    st.warning("SQL-free test mode. New Oracle records are temporary and may disappear on restart. "
               "Existing Prisma history is separate and untouched.")
refresh_contract_ui()
enable_ordered_reference_recovery()
# A warm worker may keep the previous module even after the repository updates.
with _contract_ui_lock:
    _contract_ui = import_module("oracle_contract_ui")
    if not getattr(_contract_ui, "REFERENCE_REST_BACKUP", None):
        reload(_contract_ui)
oracle_panel(production=True)


@st.cache_data(ttl=15)
def deployed_revision():
    checkout = Path(__file__).resolve().parent
    revision = os.environ.get("ATLAS_BUILD_SHA", "")
    if (checkout / ".git").exists():
        try:
            revision = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=checkout,
                stderr=subprocess.DEVNULL, text=True, timeout=2,
            ).strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return revision if re.fullmatch(r"[0-9a-f]{40}", revision) else None


revision = deployed_revision()
st.caption(f"Build commit {revision}" if revision else "Build commit unavailable")


@st.cache_data
def deployed_branch():
    branch = os.environ.get("ATLAS_BUILD_REF", "")
    if not branch:
        try:
            branch = subprocess.check_output(
                ["git", "symbolic-ref", "--quiet", "--short", "HEAD"],
                cwd=Path(__file__).resolve().parent, stderr=subprocess.DEVNULL, text=True, timeout=2,
            ).strip()
        except (OSError, subprocess.SubprocessError):
            return None
    return branch if re.fullmatch(r"[a-zA-Z0-9._/-]{1,100}", branch) else None


branch = deployed_branch()
st.caption(f"Build branch {branch}" if branch else "Build branch unavailable")
