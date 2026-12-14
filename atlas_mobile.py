"""Responsive command-center styles. No trading or data dependencies."""
import streamlit as st

MOBILE_CSS = """
<style>

.st-key-oracle_forecast_summary {
    padding: clamp(12px, 3vw, 20px);
    border: 1px solid rgba(240, 71, 126, .34);
    border-radius: 14px;
    background: linear-gradient(145deg, rgba(115, 18, 50, .26), rgba(22, 12, 20, .65));
}
.st-key-oracle_forecast_summary [data-testid="stMetric"] {
    background: transparent; border: 0; padding: 4px 0;
}
.st-key-oracle_forecast_summary [data-testid="stMetricValue"] {
    font-size: clamp(1.4rem, 5.7vw, 2.15rem);
    font-weight: 650; font-variant-numeric: tabular-nums;
}
.st-key-oracle_contract_summary [data-testid="stMetric"] {
    padding: 8px 10px;
}
.st-key-oracle_contract_summary [data-testid="stMetricValue"] {
    font-size: clamp(1.05rem, 4.3vw, 1.45rem);
    font-variant-numeric: tabular-nums;
}
@media (max-width: 700px) {
    .block-container {
        width: 100%; max-width: 100%; box-sizing: border-box;
        padding-left: max(12px, env(safe-area-inset-left, 0px));
        padding-right: max(12px, env(safe-area-inset-right, 0px));
        padding-bottom: calc(5rem + env(safe-area-inset-bottom, 0px));
    }
    .atlas-hero { margin-bottom: 0; }
    .atlas-tag, .atlas-pilot { overflow-wrap: anywhere; }
    .atlas-section { margin: 12px 0 4px; padding-top: 9px; }
    [data-testid="stVerticalBlock"] { gap: .7rem; min-width: 0; }
    [data-testid="stHorizontalBlock"] { flex-wrap: wrap !important; gap: 8px !important; min-width: 0; }
    [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
    [data-testid="stHorizontalBlock"] > [data-testid="column"] {
        flex: 1 1 calc(50% - 8px) !important;
        min-width: 0 !important; width: auto !important; max-width: 100%;
    }
    [data-testid="stMetric"] { min-width: 0; padding: 10px 9px; }
    [data-testid="stMetricValue"] { font-size: clamp(1.15rem, 5.4vw, 1.75rem); }
    [data-testid="stMetricValue"] > div,
    [data-testid="stMetricLabel"] p,
    [data-testid="stMetricDelta"] > div {
        overflow-wrap: anywhere; white-space: normal; text-overflow: clip;
    }
    [data-testid="stMetricLabel"] { min-height: 0; }
    .stButton button, .stDownloadButton button {
        width: 100%; min-height: 44px; white-space: normal;
        padding: 8px 10px; line-height: 1.2;
    }
    [data-baseweb="input"] input, [data-baseweb="select"] input,
    [data-baseweb="select"] [role="combobox"], textarea { font-size: 16px !important; }
    [data-baseweb="input"], [data-baseweb="select"] > div { min-height: 48px; }
    [data-baseweb="select"] [role="combobox"],
    [data-baseweb="select"] > div, [role="listbox"] [role="option"] {
        touch-action: manipulation;
        -webkit-tap-highlight-color: rgba(243, 75, 101, .18);
    }
    [role="listbox"] [role="option"] { min-height: 44px; }
    [role="listbox"] { overscroll-behavior: contain; }
    .st-key-oracle_navigation [data-testid="stHorizontalBlock"] {
        flex-wrap: nowrap !important;
    }
    .st-key-oracle_navigation [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:first-child {
        flex: 0 1 30% !important;
    }
    .st-key-oracle_navigation [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:last-child {
        flex: 1 1 0 !important;
    }
    .st-key-oracle_navigation [data-baseweb="select"] { min-width: 0; }

    [data-testid="stRadio"] label, [data-testid="stCheckbox"] label,
    [data-testid="stToggle"] label { min-height: 44px; align-items: center; }
    .st-key-atlas_module [role="radiogroup"] {
        display: grid !important; grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 5px !important;
    }
    .st-key-atlas_module [role="radiogroup"] label {
        margin: 0 !important; padding: 6px 3px !important;
        min-height: 46px; min-width: 0; justify-content: center;
    }
    .st-key-atlas_module [role="radiogroup"] label p {
        font-size: clamp(10px, 3.1vw, 13px); letter-spacing: 0; white-space: nowrap;
    }
    .st-key-atlas_module [role="radiogroup"] label > div:first-child { flex-shrink: 0; }
    [data-testid="stPlotlyChart"], [data-testid="stDataFrame"] { min-width: 0; max-width: 100%; }
    [data-testid="stMarkdownContainer"] p { overflow-wrap: anywhere; }
    .aztekk-watermark { bottom: calc(58px + env(safe-area-inset-bottom, 0px)); opacity: .8; }
}
@media (max-width: 359px) {
    [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
    [data-testid="stHorizontalBlock"] > [data-testid="column"] {
        flex-basis: 100% !important;
    }
    .st-key-atlas_module [role="radiogroup"] label { gap: 2px; }
    .st-key-oracle_navigation [data-testid="stHorizontalBlock"] {
        flex-wrap: wrap !important;
    }
    .st-key-oracle_navigation [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:first-child,
    .st-key-oracle_navigation [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:last-child {
        flex: 1 1 100% !important;
    }
}
</style>
"""

def apply_mobile_styles():
    st.markdown(MOBILE_CSS, unsafe_allow_html=True)
