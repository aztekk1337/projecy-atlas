"""Kalshi-specific display, with a single clock and no Coinbase proxy."""

import pandas as pd
import streamlit as st

from live_data import kalshi_markets, timestamp
from live_ui import server_opt_in
from market_dashboard import configured_kalshi, contract_quote, countdown, setting
from oracle_contract_data import INDICES, official_terms
from oracle_contract_model import features, train
from oracle_contract_service import ContractArchive, archive_path, publishable
from oracle_jsonl import utc_now
from oracle_sql_archive import SqlArchive, archive_label
from oracle_apex_ui import apex_panel
from oracle_factor_ui import factor_panel
from oracle_leviathan_ui import leviathan_panel
from oracle_leviathan_overlay import update_markers
from oracle_reference_continuity import reference_tail
from oracle_prime import attach_prime
from oracle_prime_ui import prime_panel
from oracle_cortex_ui import cortex_panel
from oracle_reversal_ui import reversal_panel, reversal_summary, update_reversal
from oracle_factors import factor_snapshot
from oracle_quant_adapter import live_forecast, settlement_call
from oracle_terminal import benchmark_chart, waiting_chart
from oracle_terminal_expansion_ui import opening_card, terminal_flow_panel

REFERENCE_CONTINUITY = 1
REFERENCE_REST_BACKUP = 1
STABLE_CHART_SLOT = "atlas_live_contract_chart"


@st.cache_data(ttl=10, max_entries=8, show_spinner=False)
def metadata(asset):
    markets, _ = kalshi_markets(asset)
    return markets


@st.cache_resource
def contract_archive(path):
    from oracle_sql_archive import SqlArchive
    if isinstance(path, SqlArchive):
        from oracle_prediction_ui import prediction_log
        import psycopg
        try:
            prediction_log(("postgres", path.dsn))
        except psycopg.Error:
            raise OSError("PostgreSQL contract archive unavailable") from None
    return ContractArchive(path)


@st.cache_data(ttl=60, max_entries=16, show_spinner=False)
def contract_model(path, asset, _archive):
    return train(_archive.samples.values(), _archive.settled(), asset)


def terminal_reference_ticks(stream, index, now, chart=False):
    """Read through either socket generation during a Streamlit code reload."""
    read_chart = getattr(stream, "reference_chart_ticks", None) if chart else None
    try:
        rows = (read_chart if callable(read_chart) else stream.reference_ticks)(index, now)
        return list(rows), None
    except TypeError:
        # A cached socket wrapper can forward an unsupported keyword to an
        # older subscription instance. Read that same subscription directly.
        subscription = getattr(stream, "reference", None)
        if getattr(stream, "connected", False) is True and subscription is not None:
            try:
                return list(subscription.view(index, now)), None
            except (AttributeError, TypeError, ValueError):
                pass
        return [], "Official reference feed is temporarily unavailable. Waiting for a compatible feed snapshot."


@st.cache_resource(max_entries=1, show_spinner=False)
def benchmark_rest(key_id, pem):
    from oracle_reference_rest import BenchmarkRest

    return BenchmarkRest(key_id, pem)


def official_rest_view(terms):
    if (not terms or terms.index != "BRTI"
            or not server_opt_in("ATLAS_KALSHI_AUTHORIZED")
            or not server_opt_in("ATLAS_CFBENCHMARKS_AUTHORIZED")
            or setting("ATLAS_CFBENCHMARKS_REST_BACKUP", "true") != "true"):
        return [], None
    key_id, pem = setting("ATLAS_KALSHI_KEY_ID"), setting("ATLAS_KALSHI_PRIVATE_KEY")
    if not key_id or not pem:
        return [], "REST backup requires existing Kalshi API credentials"
    try:
        return benchmark_rest(key_id, pem).view()
    except (ValueError, TypeError):
        return [], "REST backup credentials could not be loaded"


def _public_guide(asset, terms, research, now):
    if not terms or research.get("probability_yes") is not None:
        return None
    from oracle_public_guide import public_research

    try:
        return public_research(asset, terms, now)
    except Exception:
        return None


def _with_public_guide(asset, terms, research, now):
    guide = _public_guide(asset, terms, research, now)
    return {**research, **guide} if guide else research


@st.fragment(run_every="1s")
def contract_panel(asset, kalshi_only=False):
    # An empty delta unmounts the chart while this fragment computes its next frame.
    chart_slot = st.container(key=STABLE_CHART_SLOT) if kalshi_only else None
    now = utc_now()
    quote = contract_quote(asset)
    if quote.get("contract"):
        from market_dashboard import coinbase_connection, kraken_trade_connection
        from oracle_prereversal import attach_spot
        streams = {}
        if server_opt_in("ATLAS_LEVIATHAN_SHADOW") and server_opt_in("ATLAS_COINBASE_AUTHORIZED"):
            streams["Coinbase"] = coinbase_connection()
        if server_opt_in("ATLAS_LEVIATHAN_SHADOW") and server_opt_in("ATLAS_KRAKEN_AUTHORIZED"):
            streams["Kraken"] = kraken_trade_connection()
        attach_spot(quote, asset, now.timestamp(), streams)
    market = quote.get("contract")
    if not market:
        def open_now(row):
            opened, closes = timestamp(row.get("open")), timestamp(row.get("close"))
            return bool(opened and closes and opened <= now < closes)

        market = next((row for row in metadata(asset) if open_now(row)), None)
        if market:
            status = quote.get("status")
            quote = {**quote, **market, "contract": market,
                     "status": "Public snapshot" if status in (None, "Disabled", "Disconnected") else status}
    if not kalshi_only:
        st.markdown("#### Kalshi contract forecast")
    if not market or not timestamp(market.get("close")) or now >= timestamp(market["close"]):
        st.info("Active contract unavailable. Waiting for synchronized Kalshi metadata.")
        if quote.get("error"):
            st.caption(quote["error"])
        update_reversal(None, {}, now)
        if chart_slot is not None:
            with chart_slot:
                waiting_chart(INDICES[asset])
        return
    terms = official_terms(asset, market)
    ticks = chart_ticks = []
    stream, reference_status = reference_connection_status()
    reference_error = None
    if terms and stream:
        observed_at = utc_now()
        chart_ticks, reference_error = terminal_reference_ticks(stream, terms.index, observed_at, chart=kalshi_only)
        ticks = reference_tail(st.session_state.setdefault("atlas_official_reference_tail", {}),
                               terms.index, chart_ticks, observed_at)
        if reference_error:
            reference_status = reference_error
            st.caption(reference_error)
    micro = None
    if terms and stream and server_opt_in("ATLAS_MICROFLOW_SHADOW"):
        try:
            micro = stream.micro_view(terms.ticker, utc_now().timestamp())
            if micro:
                quote["microflow"] = {field: micro[field] for field in ("source", "version", "features")}
        except (ArithmeticError, AttributeError, KeyError, TypeError, ValueError):
            micro = None
    if terms and stream and not ticks and not reference_error:
        diagnostics = stream.reference_diagnostics(terms.index, utc_now())
        if diagnostics:
            reference_status = diagnostics[0]["Status"]
    if asset == "BTC" and not kalshi_only:
        from oracle_confirmed_ui import live_call_panel

        live_call_panel(terms, now, ticks)
    if kalshi_only:
        from oracle_confirmed_ui import call_snapshot
        from oracle_terminal_summary import terminal_summary

        research, forecast_at = render_live_math(terms, ticks, quote, reference_status if not ticks else None, display=False)
        from oracle_reversal import enrich_estimate
        research, quote = enrich_estimate(research, quote, ticks, forecast_at, asset=asset)
        reversal = update_reversal(terms, research, forecast_at)
        confirmed = call_snapshot(terms, forecast_at) if asset == "BTC" else None
        if (confirmed and confirmed["label"] in ("WAITING", "OBSERVING", "CONFIRMING")
                and research.get("probability_yes") is None and reference_status and not ticks):
            confirmed = {**confirmed, "label": "FEED WAIT", "detail": f"CF Benchmarks · {reference_status}"}
        rest_ticks, rest_status, using_rest = [], None, False
        if not chart_ticks or (terms and research.get("warmup_ticks") is not None
                               and (terms.closes - forecast_at).total_seconds() > 60):
            rest_ticks, rest_status = official_rest_view(terms)
        if rest_ticks:
            from oracle_reference_rest import merge_verified_ticks

            forecast_at = utc_now()
            combined, mismatch = merge_verified_ticks(ticks, rest_ticks, forecast_at.timestamp())
            if mismatch:
                rest_status = "REST and WebSocket values did not match; using WebSocket only"
            elif any(item.get("transport") == "CF Benchmarks REST" for item in combined):
                # Final-minute calculations need official settlement-window fields, not
                # just prices. Keep confirmed calls, archives and reversals socket-only.
                using_rest = True
                if (terms.closes - forecast_at).total_seconds() > 60:
                    preview, forecast_at = render_live_math(terms, combined, quote, display=False)
                    preview["reason"] = "REST backup · " + str(preview.get("reason") or "experimental estimate")
                    research = preview
                chart_ticks = combined
        shown = _with_public_guide(asset, terms, research, forecast_at)
        summary = terminal_summary(asset, terms, market, shown, quote, reversal, forecast_at, confirmed)
    else:
        with st.container(key="oracle_forecast_summary"):
            research, forecast_at = render_live_math(terms, ticks, quote, reference_status if not ticks else None)
            from oracle_reversal import enrich_estimate
            research, quote = enrich_estimate(research, quote, ticks, forecast_at, asset=asset)
            guide = _public_guide(asset, terms, research, forecast_at)
            if guide:
                st.markdown(f"#### Coinbase guide · **{settlement_call(guide['probability_yes'])}**")
                st.caption(guide["reason"])
            reversal = update_reversal(terms, research, forecast_at)
            reversal_summary(reversal, forecast_at)
        with st.container(key="oracle_contract_summary"):
            first, second = st.columns(2)
            first.metric("Time left", countdown(market["close"], now.timestamp()))
            second.metric("Price to beat", f"${terms.target:,.{terms.precision}f}" if terms else "Unavailable")
            if ticks:
                index = ticks[-1]["price"]
                first, second = st.columns(2)
                first.metric("CF Benchmarks index", f"${index:,.{terms.precision}f}")
                second.metric("Distance to target", f"{index - float(terms.target):+,.{terms.precision}f} USD")
            st.caption(f"Kalshi quotes · {quote.get('status', 'Unavailable')} · bid / ask")
            yes, no = st.columns(2)
            for column, side in ((yes, "yes"), (no, "no")):
                values = [quote.get(f"{side}_{field}") for field in ("bid", "ask")]
                shown = " / ".join("—" if value is None else f"{100 * value:.1f}¢" for value in values)
                column.caption(f"**{side.upper()}** {shown}")
    marker_state = None
    if terms and server_opt_in("ATLAS_LEVIATHAN_SHADOW"):
        at = utc_now().timestamp()
        key = "oracle_leviathan_markers"
        history = st.session_state.get(key, {})
        prior = history.get("state") if history.get("ticker") == terms.ticker else None
        current = update_markers(prior, quote.get("leviathan"), at)
        st.session_state[key] = {"ticker": terms.ticker, "state": current}
        if kalshi_only:
            marker_state = current
        elif st.checkbox("Show volume events on the reference chart", key="oracle_show_volume_markers"):
            marker_state = current
    if kalshi_only:
        if terms:
            from oracle_terminal_summary import terminal_overlays

            overlays = terminal_overlays(terms, research, summary, forecast_at, quote)
            with chart_slot:
                benchmark_chart(terms, chart_ticks, None if using_rest else marker_state,
                                summary=summary, now=forecast_at, overlays=overlays)
                if rest_status:
                    st.caption(f"Official BTC REST backup{' in use' if using_rest else ''} · {rest_status}")
        else:
            st.warning("Verified contract terms unavailable. Waiting for official chart data.")
            with chart_slot:
                waiting_chart(INDICES[asset])
    elif ticks:
        if marker_state is None:
            benchmark_chart(terms, ticks)
        else:
            benchmark_chart(terms, ticks, marker_state)
    elif terms and not kalshi_only:
        render_coinbase_experiment(asset, terms)
    # Streamlit renders even collapsed expanders. Keep secondary charts opt-in
    # at the one-second cadence, regardless of the selected storage backend.
    if kalshi_only:
        if not st.toggle("Show advanced diagnostics", key="oracle_advanced_diagnostics"):
            st.caption("Live chart and prediction continue at 1 Hz; research is recorded in the background.")
            return
    terminal_flow_panel(asset, quote, micro, utc_now())
    leviathan_panel(asset, quote, utc_now())
    if terms and server_opt_in("ATLAS_QUANT_SHADOW_AUTHORIZED") and (root := archive_path(setting)):
        from oracle_quant_ui import quant_archive

        try:
            if isinstance(root, SqlArchive):
                from oracle_live_archive import live_archive
                from oracle_quant_adapter import LIVE_VERSION
                opening_card(terms, sql_view=live_archive(root, terms.ticker, LIVE_VERSION))
            else:
                opening_card(terms, quant_archive(root), contract_archive(root))
        except (OSError, ValueError):
            st.caption("Opening forecast archive unavailable.")
    render_live_details(asset, terms, quote, research, forecast_at, reversal)
    with st.expander("Validated machine-learning forecast"):
        if st.toggle("Show validated ML forecast", key="oracle_show_validated"):
            render_validated_contract(asset, terms, ticks, quote, utc_now())
    with st.expander("Market depth and latest trade"):
        depth = quote.get("depth_5")
        if depth is not None:
            st.caption(f"Top five levels · YES size {depth['yes']:,.2f} · NO size {depth['no']:,.2f}")
        else:
            st.caption("Fresh order-book depth unavailable.")
        trade = quote.get("trade")
        if trade and trade.get("source") is not None:
            payload = trade["value"]
            st.caption(f"Latest observed trade · {payload.get('count_fp', '—')} contracts · "
                       f"YES {payload.get('yes_price_dollars', '—')} USD · source "
                       f"{pd.Timestamp(trade['source'], unit='s', tz='UTC'):%H:%M:%S} UTC")
        if volume := quote.get("volume_observation"):
            st.caption(f"Observed contract volume · {volume['volume']:,.2f}")
    with st.expander("CF Benchmarks subscription diagnostics"):
        show_reference_diagnostics(asset)
    with st.expander("Contract details and settlement rules"):
        st.write(market["ticker"])
        opened, closed = timestamp(market.get("open")), timestamp(market.get("close"))
        if opened and closed:
            st.caption(f"{opened:%b %d, %H:%M}–{closed:%H:%M} UTC")
        st.write(market.get("rules") or "Rules unavailable.")
        st.write(market.get("secondary_rules") or "")


def render_validated_contract(asset, terms, ticks, quote, now):
    root = archive_path(setting)
    if not root:
        st.caption("The validated model needs a historical validation archive.")
        return
    if terms is None or not ticks:
        st.caption("The validated model needs fresh official index data and verified contract terms.")
        return
    try:
        archive = contract_archive(root)
        model = contract_model(root, asset, archive)
        if model is None:
            st.caption("No validated ML model for this contract horizon yet.")
            return
        writer = None if isinstance(root, SqlArchive) or server_opt_in("ATLAS_ORACLE_EXTERNAL_COLLECTOR") else archive
        estimate, identity = publishable(writer, terms, ticks, quote, now, model)
        if estimate is None:
            reason = ("Current official index or volume inputs are incomplete."
                      if features(terms, ticks, quote.get("volume_observation"), now) is None
                      else "No validated ML model for this contract horizon yet.")
            st.caption(reason)
            return
        a, b = st.columns(2)
        a.metric("Validated ML YES", f"{estimate:.1%}")
        b.metric("Validated ML NO", f"{1 - estimate:.1%}")
        st.caption(f"{model.version} · " + (f"Recorded checkpoint {identity}" if identity else "Live estimate"))
        bid, ask = quote.get("yes_bid"), quote.get("yes_ask")
        if quote["status"] == "Live" and bid is not None and ask is not None and 0 <= bid <= ask <= 1:
            spread = estimate - (bid + ask) / 2
            st.write(f"Validated ML YES − Kalshi YES midpoint {spread:+.1%}")
            if abs(spread) >= .15:
                st.warning("Large discrepancy. Investigate timing, liquidity, and model calibration.")
        st.dataframe(pd.DataFrame.from_dict(model.scores, orient="index"))
    except (OSError, ValueError):
        st.warning("The validated model or its historical archive is unavailable.")


@st.cache_resource
def temporary_research(webhook):
    from oracle_temporary_research import TemporaryResearch

    return TemporaryResearch(webhook, runtime_heartbeat=True)


def configured_temporary_research():
    webhook = setting("ATLAS_DISCORD_WEBHOOK_URL") if server_opt_in("ATLAS_QUANT_DISCORD_AUTHORIZED") else None
    try:
        return temporary_research(webhook)
    except ValueError:
        st.warning("The research Discord webhook configuration is invalid.")
        return temporary_research(None)


def render_live_math(terms, ticks, quote, reference_status=None, display=True):
    now = utc_now()
    research = live_forecast(terms, ticks, now)
    if terms:
        research["factors"] = factor_snapshot(terms, ticks, quote, research, now)
        if quote.get("leviathan"):
            research["leviathan"] = quote["leviathan"]
        if quote.get("spot"):
            research["spot"] = quote["spot"]
        attach_prime(terms, ticks, quote, research, now)
        if quote.get("microflow"):
            research["microflow"] = quote["microflow"]
    if not display:
        return research, now
    gaussian = research.get("probability_yes")
    outcome = settlement_call(gaussian)
    if outcome == "NEUTRAL":
        displayed = round(100 * gaussian, 1)
        lean = "YES" if displayed > 50 else "NO" if displayed < 50 else None
        st.markdown(f"#### Experimental lean · **{lean}**" if lean else "#### Experimental lean · **Even odds**")
        st.caption("Low confidence · Forecast remains neutral")
    elif gaussian is not None:
        st.markdown(f"#### Experimental live lean · **{outcome}**")
    else:
        st.markdown("#### Experimental live lean · Insufficient evidence")
    a, b = st.columns(2)
    a.metric("Experimental YES", f"{gaussian:.1%}" if gaussian is not None else "Unavailable")
    b.metric("Experimental NO", f"{1 - gaussian:.1%}" if gaussian is not None else "Unavailable")
    if gaussian is not None:
        st.progress(gaussian)
        st.caption("Experimental settlement forecast · Fresh CF Benchmarks")
    else:
        st.info(research["reason"])
        if terms and reference_status:
            st.caption(f"CF Benchmarks {terms.index} · {reference_status}")
        if "warmup_ticks" in research:
            st.progress(min(1., research["warmup_ticks"] / 30), text="Reference feed warm-up")
    return research, now


def render_live_details(asset, terms, quote, research, now, reversal):
    if terms is None:
        return
    apex_panel(terms, research, quote, now, reversal)
    gaussian = research.get("probability_yes")
    if gaussian is None:
        factor_panel(research["factors"], research)
        prime_panel(terms, research)
        reversal_panel(reversal)
        cortex_panel(terms, research, reversal, now)
        return
    simulation = research["simulation"]
    event = pd.Timestamp(research["source_ms"], unit="ms", tz="UTC")
    with st.expander("Model details and feed timing"):
        st.caption(f"Gaussian with measured EWMA volatility · {research['observed_count']}/60 official window observations · "
                   f"Required remaining average {research['required_average']:,.{terms.precision}f} USD")
        p = simulation["probability_yes"]
        low, high = simulation["simulation_probability_interval"]
        st.caption(f"Student-t Monte Carlo YES {p:.1%} · NO {1-p:.1%} · "
                   f"simulation sampling interval {low:.1%}–{high:.1%}")
        outcome = settlement_call(gaussian)
        st.caption(f"Data quality · Fresh official CF Benchmarks · Model agreement · "
                   f"{'Agree' if outcome == settlement_call(p) else 'Disagree'} · "
                   f"EWMA volatility {research['sigma_dollars_per_sqrt_second']:.4g} USD/√s")
        bid, ask = quote.get("yes_bid"), quote.get("yes_ask")
        observation = quote.get("event") or {}
        source, received = observation.get("source"), observation.get("received")
        if (quote.get("status") == "Live" and (quote.get("contract") or {}).get("ticker") == terms.ticker
                and source is not None and received is not None
                and now.timestamp() - 3 <= source <= received <= now.timestamp()
                and bid is not None and ask is not None and 0 <= bid <= ask <= 1):
            midpoint = (bid + ask) / 2
            difference = 100 * (gaussian - midpoint)
            st.caption(f"Kalshi YES midpoint {midpoint:.1%} · Oracle YES difference {difference:+.1f} percentage points. "
                       "Research comparison only.")
        st.caption(f"Gaussian Monte Carlo YES {simulation['gaussian_probability_yes']:.1%} · "
                   f"{simulation['paths']} paths")
        st.caption(f"Conditional 90% settlement range {research['low_90']:,.4f}–{research['high_90']:,.4f} USD")
        st.caption(f"Reference source {event:%H:%M:%S UTC} · feed receipt lag "
                   f"{(research['received'] - research['source_ms'] / 1000) * 1000:,.0f} ms · "
                   f"source age at calculation {max(0, now.timestamp() - research['source_ms'] / 1000):.2f} s")
    factor_panel(research["factors"], research)
    prime_panel(terms, research)
    reversal_panel(reversal)
    cortex_panel(terms, research, reversal, now)
    if server_opt_in("ATLAS_QUANT_SHADOW_AUTHORIZED"):
        state = st.session_state.setdefault("oracle_probability_history", {})
        series = state.get("points", []) if state.get("ticker") == terms.ticker else []
        if not series or series[-1]["Source UTC"] != event:
            series = [*series[-119:], {"Source UTC": event, "YES": gaussian, "NO": 1 - gaussian}]
        state.update(ticker=terms.ticker, points=series)
        with st.expander("Probability history"):
            st.caption("Recent experimental readings for this contract in this browser session.")
            st.line_chart(pd.DataFrame(series), x="Source UTC", y=["YES", "NO"], height=175)
    if not server_opt_in("ATLAS_QUANT_SHADOW_AUTHORIZED"):
        st.caption("Research recording is off. Live calculations continue.")
        return
    from oracle_quant_capture import research_row

    root = archive_path(setting)
    row = research_row(terms, now, research, quote)
    remote = setting("ATLAS_ORACLE_HISTORY_URL") and setting("ATLAS_ORACLE_HISTORY_TOKEN")
    if server_opt_in("ATLAS_ORACLE_EXTERNAL_COLLECTOR") and (root or remote):
        st.caption("Research checkpoints are recorded by the external collector.")
        return
    if isinstance(root, SqlArchive):
        st.caption("PostgreSQL research checkpoints are recorded by the background collector.")
        return
    if root:
        if row:
            from oracle_quant_ui import quant_archive
            try:
                quant_archive(root).record_estimate(terms, quote, now, research)
                st.caption(f"Research checkpoint saved to {archive_label(root)}.")
                return
            except (OSError, ValueError):
                st.warning("Durable research write failed.")
        else:
            st.caption(f"{archive_label(root)} records research at contract checkpoints.")
            return
    st.warning("Temporary recording only. The process can lose these records when it sleeps or restarts.")
    temporary = configured_temporary_research()
    session_ids = st.session_state.setdefault("oracle_live_math_session", {})
    if row and row["id"] not in session_ids and temporary.record(row):
        session_ids[row["id"]] = asset
    session_count = sum(value == asset for value in session_ids.values())
    issued, resolved = temporary.counts(asset)
    st.caption(f"{session_count} checkpoints recorded by this browser session")
    st.caption(f"Temporary research records for {asset} · {issued} issued · {resolved} verified · up to 1,024 per process")


def reference_connection_status():
    if not server_opt_in("ATLAS_KALSHI_AUTHORIZED"):
        return None, "Kalshi market data authorization is disabled"
    if not setting("ATLAS_KALSHI_KEY_ID") or not setting("ATLAS_KALSHI_PRIVATE_KEY"):
        return None, "Kalshi signing configuration is missing"
    if not server_opt_in("ATLAS_CFBENCHMARKS_AUTHORIZED"):
        return None, "CF Benchmarks authorization is disabled in server configuration"
    try:
        return configured_kalshi(), "Waiting for official index ticks"
    except (ValueError, TypeError):
        return None, "Kalshi signing configuration is invalid"


def show_reference_diagnostics(asset):
    connection, status = reference_connection_status()
    if connection:
        st.dataframe(pd.DataFrame(connection.reference_diagnostics(INDICES[asset], utc_now())), hide_index=True)
        st.caption("The 1 Hz channel carries official settlement-window fields. The optional 5 Hz channel is measured separately.")
    else:
        st.caption(status)


def render_coinbase_experiment(asset, terms):
    if not (server_opt_in("ATLAS_COINBASE_CONTRACT_RESEARCH") and server_opt_in("ATLAS_COINBASE_AUTHORIZED")):
        return
    from oracle_coinbase_proxy import proxy_forecast
    from oracle_prediction_ui import coinbase_feed, start_sampler

    with st.expander("Experimental Coinbase proxy"):
        st.warning("Coinbase USD research estimate. Official Kalshi settlement uses CF Benchmarks.")
        feed = coinbase_feed()
        start_sampler(feed)
        simulate = st.checkbox("Include Student-t simulation", key="oracle_proxy_simulate")
        proxy = proxy_forecast(terms, feed.latest(asset), utc_now(), simulate=simulate)
        if proxy is None:
            st.caption("No eligible Coinbase observation. This research mode abstains during the final settlement minute.")
            return
        st.metric("Experimental Gaussian YES", f"{proxy['probability_yes']:.1%}")
        st.caption(f"Coinbase close {proxy['coinbase_close']:,.4f} USD · {proxy['coinbase_observed_at']} · "
                   f"conditional 90% model interval {proxy['lower']:,.4f}–{proxy['upper']:,.4f}")
        if simulate:
            st.metric("Experimental Student-t YES", f"{proxy['simulation']['probability_yes']:.1%}")
