"""Server-rendered Crimson navigation for the production market views."""

import streamlit as st

MARKETS = (("crypto", "Crypto", ":material/currency_bitcoin:"),
           ("finance", "Finance", ":material/monitoring:"),
           ("fomo", "FOMO Radar", ":material/radar:"))

NAV_CSS = """
<style>
[data-testid="stSidebar"]:has(.st-key-atlas_nav) {
    background: linear-gradient(165deg, #200b14, #10080e 65%);
    border-right: 1px solid #4a2331;
}
.st-key-atlas_nav [data-testid="stBaseButton-primary"] {
    background: #9d2445;
    color: #fff2f6;
    border-color: #d55176;
}
.st-key-atlas_nav button { min-height: 44px; transition: background-color .16s ease; }
.st-key-atlas_nav button:focus-visible { outline: 2px solid #ffa0b8; outline-offset: 2px; }
@media (min-width: 769px) {
    [data-testid="stSidebar"]:has(.st-key-atlas_icon_rail)[data-collapsed="false"] {width: 80px !important; min-width: 80px !important;}
    [data-testid="stSidebar"]:has(.st-key-atlas_icon_rail) [data-testid="stSidebarUserContent"] {
        padding: 8px !important;
    }
}
@media (prefers-reduced-motion: reduce) { .st-key-atlas_nav button {transition: none;} }
</style>
"""


def category_value(value):
    return value if value in {item[0] for item in MARKETS} else "crypto"


def change_market(name):
    st.query_params["atlas_market"] = name


def market_sidebar():
    category = category_value(st.query_params.get("atlas_market"))
    compact = st.query_params.get("atlas_rail") == "1"
    st.html(NAV_CSS)
    with st.sidebar, st.container(key="atlas_nav"):
        with st.container(key="atlas_icon_rail" if compact else "atlas_nav_expanded"):
            if not compact:
                st.markdown("### Markets")
                st.caption("Kalshi contracts & DEX research")
            for slug, name, icon in MARKETS:
                # Material syntax supplies an icon without decorative text in rail mode.
                st.button(icon if compact else name, icon=None if compact else icon,
                             help="Solana pools · paper only" if slug == "fomo" else f"{name} 15-minute markets",
                             key=f"atlas_nav_{slug}",
                             type="primary" if category == slug else "secondary", width="stretch",
                             on_click=change_market, args=(slug,))
            if st.button(":material/chevron_right:" if compact else "Collapse navigation",
                         icon=None if compact else ":material/chevron_left:", key="atlas_nav_collapse",
                         help="Expand market navigation" if compact else "Collapse market navigation",
                         width="stretch"):
                if compact:
                    del st.query_params["atlas_rail"]
                else:
                    st.query_params["atlas_rail"] = "1"
                st.rerun()
    return category


def remember_choice(parameter, widget):
    st.query_params[parameter] = st.session_state[widget]


def selection(parameter, options):
    stored = st.query_params.get(parameter)
    return options.index(stored) if stored in options else 0
