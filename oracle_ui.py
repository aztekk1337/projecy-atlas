"""Oracle read-only research predictions and market display; no contract settlement or execution."""
import streamlit as st
from oracle_prediction_ui import activate_recording, configured_storage, prediction_panel
from oracle_feed import ASSETS
import plotly.graph_objects as go

# Fixed synthetic values, not crypto prices, live markets, or model outputs.
DEMO_PATH = (100, 100.2, 99.9, 100.4, 100.1, 100.5, 100.3, 100.8,
             100.6, 100.9, 100.7, 101.1, 100.8, 101.3, 101.2, 101.5)

def preview_chart():
    fig = go.Figure(go.Scatter(
        x=list(range(len(DEMO_PATH))), y=DEMO_PATH, mode="lines",
        name="Synthetic series", line=dict(color="#dc4565", width=3),
        fill="tozeroy", fillcolor="rgba(190,40,75,.12)",
        hovertemplate="Demo index: %{y:.2f}<extra></extra>"))
    fig.add_hline(y=100.8, line_dash="dot", line_color="#b79ae8",
                  annotation_text="Example threshold")
    fig.update_layout(template="plotly_dark", paper_bgcolor="#100912",
                      plot_bgcolor="#100912", height=265, showlegend=False,
                      margin=dict(l=10,r=12,t=22,b=12),
                      xaxis=dict(title="Illustrative sample", showgrid=False),
                      yaxis=dict(title="Demo index", range=[99.6,101.8], gridcolor="#382133"),
                      font=dict(color="#e9d6e4"))
    return fig

def recording_status():
    if not configured_storage():
        st.caption("Persistent recording is off. Kalshi mathematical forecasts use the official feed.")
        return
    problem = activate_recording()
    if problem:
        st.warning(problem)


def oracle_panel(production=False):
    st.html("""<style>
    .oracle-hero{position:relative;overflow:hidden;border:1px solid #794052;border-radius:6px;padding:12px 16px;background:radial-gradient(ellipse at 90% 15%,#44213d 0%,transparent 55%),linear-gradient(135deg,#220a16,#0e0812);margin-bottom:4px}
    .oracle-hero::after{content:"";position:absolute;inset:6px;border:1px solid #ad688233;pointer-events:none}
    .oracle-overline{position:relative;z-index:1;color:#e2a0bb;font-size:.69rem;letter-spacing:.19em;font-weight:700}
    .oracle-title{position:relative;z-index:1;font:700 clamp(1.7rem,6vw,3rem) Georgia,serif;letter-spacing:.05em;color:#fff0f5;margin:9px 0;text-shadow:0 0 18px #d66c8a66}
    .oracle-sub{position:relative;z-index:1;color:#dcc2d4;font-size:.85rem;max-width:75%}
    .oracle-seal{position:absolute;width:116px;height:116px;right:12px;top:13px;border:1px solid #a5668e88;border-radius:50%;box-shadow:0 0 0 12px #ad668211,0 0 35px #bd668433;display:grid;place-items:center}
    .oracle-seal::before{content:"";width:77px;height:77px;position:absolute;border:1px dashed #c98baa99;border-radius:50%;animation:oracle-orbit 25s linear infinite}
    .oracle-seal::after{content:"";width:35px;height:35px;border:1px solid #f5a8c3;transform:rotate(45deg);box-shadow:0 0 20px #f8559588,inset 0 0 15px #f8559555;background:#42132a}
    @keyframes oracle-orbit{to{transform:rotate(360deg)}}
    @media(prefers-reduced-motion:reduce){.oracle-seal::before{animation:none}}
    .oracle-state{display:inline-block;position:relative;z-index:1;margin-top:14px;border:1px solid #9f657d;color:#f2bad1;border-radius:4px;padding:5px 8px;font-size:.65rem;letter-spacing:.12em;background:#1b0a15}
    .oracle-probs{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin:5px 0 10px}
    .oracle-prob{border:1px solid #593140;background:#170c16;border-radius:5px;padding:12px}
    .oracle-prob small{display:block;font-size:.72rem;color:#d8bdcc;overflow-wrap:anywhere;line-height:1.3}
    .oracle-prob strong{display:block;font-size:clamp(1.7rem,5vw,2.5rem);font-variant-numeric:tabular-nums}
    .oracle-meter{height:7px;border-radius:5px;overflow:hidden;display:flex;background:#321723;margin-bottom:6px}
    .oracle-meter i{display:block;height:100%}
    .oracle-hero.is-production{padding:8px 12px;display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:0}
    .oracle-hero.is-production .oracle-title{font:700 .98rem/1.3 system-ui,sans-serif;margin:0;letter-spacing:.08em}
    .oracle-hero.is-production .oracle-overline{font-size:.59rem;letter-spacing:.1em}
    .oracle-hero.is-production .oracle-sub,.oracle-hero.is-production .oracle-seal{display:none}
    .oracle-hero.is-production::after{display:none}
    @media(max-width:600px){.oracle-hero{padding:11px 13px}.oracle-seal{display:none}.oracle-sub{max-width:83%}.oracle-prob{padding:9px}.oracle-probs{gap:7px}.oracle-overline{font-size:.63rem;letter-spacing:.1em}.oracle-title{font-size:clamp(1.45rem,6.5vw,2.2rem)}.oracle-state{letter-spacing:.06em}}
    </style>
    <div class="oracle-hero">
    <div class="oracle-seal" aria-hidden="true"></div>
    <div class="oracle-overline">CRIMSON PROTOCOL</div>
    <h1 class="oracle-title">ORACLE SCANNER</h1>
    <div class="oracle-sub">Contract-Aware Intelligence</div>
    </div>""".replace('class="oracle-hero"', 'class="oracle-hero is-production"' if production else 'class="oracle-hero"'))
    if production:
        production_panel()
        return
    st.selectbox("Market", ASSETS, key="oracle_asset", filter_mode=None)
    with st.expander("Oracle information"):
        st.caption("15-minute Coinbase direction research and read-only Kalshi contract quotes.")
        demo = st.toggle("Show illustrative demo values", value=False, key="oracle_demo")
    asset = st.session_state.oracle_asset
    if demo:
        st.caption("Illustrative contract type.")
        st.html("""<div class="oracle-probs">
        <div class="oracle-prob"><small>DEMO YES PROBABILITY</small><strong style="color:#55d4af">64%</strong></div>
        <div class="oracle-prob"><small>DEMO NO PROBABILITY</small><strong style="color:#ff667c">36%</strong></div>
        </div><div class="oracle-meter" aria-label="Example YES 64 percent, NO 36 percent"><i style="width:64%;background:#55d4af"></i><i style="width:36%;background:#e84d6b"></i></div>""")
        a,b=st.columns(2)
        a.metric("Example market YES price","59¢")
        b.metric("Example expiration","08:42")
        st.caption("Fixed mock values; not a forecast, actual quote, or running countdown. All assets share the same design fixture.")
        st.plotly_chart(preview_chart(),use_container_width=True,config={"displaylogo":False,"scrollZoom":False,"responsive":True})
        st.caption("Synthetic chart — not actual market data or projected prices.")
        st.metric("Example virtual bankroll", "$50.00")
        a, b = st.columns(2)
        a.button("Paper YES", disabled=True, width="stretch")
        b.button("Paper NO", disabled=True, width="stretch")
    else:
        view = st.radio("Oracle view", ["Live chart", "Performance & prediction log", "Model laboratory", "Infrastructure health"],
                        horizontal=True, key="oracle_performance_view")
        if view == "Model laboratory":
            recording_status()
            from oracle_quant_ui import quant_panel
            quant_panel(asset)
            return
        if view == "Infrastructure health":
            recording_status()
            from infrastructure_health import infrastructure_panel
            infrastructure_panel(asset)
            return
        mode = st.radio("Forecast mode", ["Kalshi contract", "Coinbase direction research"],
                        horizontal=True, key="oracle_forecast_mode")
        if view == "Performance & prediction log":
            recording_status()
            from oracle_performance import performance_panel
            performance_panel(asset, mode)
        elif mode == "Kalshi contract":
            from oracle_contract_ui import contract_panel
            contract_panel(asset)
            recording_status()
        else:
            recording_status()
            prediction_panel(asset)

def production_panel():
    from live_ui import server_opt_in
    from market_dashboard import setting
    from oracle_contract_service import archive_path

    # Start an authorized temporary publisher even when CF is still warming up.
    if (server_opt_in("ATLAS_QUANT_DISCORD_AUTHORIZED") and setting("ATLAS_DISCORD_WEBHOOK_URL")
            and not archive_path(setting) and not server_opt_in("ATLAS_ORACLE_EXTERNAL_COLLECTOR")):
        from oracle_contract_ui import configured_temporary_research

        configured_temporary_research()

    from atlas_market_nav import market_sidebar, remember_choice, selection

    # Opening a deep link to Finance or FOMO must still start the configured
    # Oracle collector while the embedded app is awake.
    recording_status()
    category = market_sidebar()
    if category == "fomo":
        from atlas_fomo_ui import fomo_panel

        fomo_panel()
        return
    if category == "finance":
        from oracle_finance_ui import finance_panel

        finance_panel()
        with st.expander("Live Intel"):
            if st.toggle("Show official announcements", key="atlas_finance_intel"):
                from oracle_terminal_expansion_ui import live_intel_panel

                live_intel_panel()
        return

    # Fixed-choice, noneditable selects avoid keyboard/AutoFill taking the first
    # tap on iOS. Keep navigation outside the one-second chart fragment.
    with st.container(key="oracle_navigation"):
        market_control, view_control = st.columns([1, 2], gap="small")
        market_control.selectbox("Market", ASSETS, key="oracle_asset", index=selection("atlas_crypto", ASSETS),
                                 filter_mode=None, on_change=remember_choice, args=("atlas_crypto", "oracle_asset"))
        asset = st.session_state.oracle_asset
        if st.session_state.pop("atlas_reset_crypto_view", False):
            st.session_state["oracle_performance_view"] = "Live Probability Engine"
        page = view_control.selectbox("Oracle view", [
            "Live Probability Engine", "Market Scanner", "FOMO Radar", "Finance 15m", "Prediction History",
            "Model Performance", "Test Lab", "Live Intel", "System Health", "Settings",
        ], key="oracle_performance_view", filter_mode=None)
    if page in ("Prediction History", "Model Performance", "System Health"):
        from atlas_scheduled_ui import scheduled_panel

        scheduled_panel(asset)
    if page == "Live Probability Engine":
        from oracle_contract_ui import contract_panel

        contract_panel(asset, kalshi_only=True)
        return
    if page == "Market Scanner":
        from oracle_scanner import scanner_panel

        scanner_panel()
        with st.expander("Discover more Kalshi crypto series"):
            if st.toggle("Load additional crypto markets", key="atlas_discover_crypto"):
                from oracle_finance_ui import additional_crypto_panel

                additional_crypto_panel()
    elif page in ("Finance 15m", "FOMO Radar"):
        st.query_params["atlas_market"] = "finance" if page == "Finance 15m" else "fomo"
        st.session_state["atlas_reset_crypto_view"] = True
        st.rerun()
    elif page in ("Prediction History", "Model Performance"):
        from oracle_performance import kalshi_performance
        from oracle_jsonl import utc_now

        st.button("Refresh prediction log")
        kalshi_performance(asset, utc_now(), view=page)
    elif page == "Test Lab":
        from oracle_test_lab import test_lab

        test_lab(asset)
    elif page == "Live Intel":
        from oracle_terminal_expansion_ui import live_intel_panel

        live_intel_panel()
    elif page == "System Health":
        from infrastructure_health import infrastructure_panel

        infrastructure_panel(asset, kalshi_only=True)
    else:
        st.header("Oracle settings")
        st.caption("This application forecasts Kalshi settlements. It has no execution controls.")
        st.write("Market access, retention permission, and Discord credentials are configured by the server operator.")
        st.markdown("[Production configuration guide](https://github.com/aztekk1337/projecy-atlas/blob/main/infra/production-activation.md)")
