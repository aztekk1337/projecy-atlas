"""Live Oracle metrics and the Crimson Protocol prediction history panel."""

import numpy as np
import pandas as pd
import streamlit as st

STATUSES = ("Correct", "Incorrect", "Pending", "Unverifiable")
WINDOWS = {"Daily": 1, "Weekly": 7, "Monthly": 30, "Lifetime": None}


def performance_frame(rows):
    frame = pd.DataFrame(rows)
    if frame.empty:
        return frame
    frame["issued_at"] = pd.to_datetime(frame.issued_at, utc=True)
    frame["direction_up"] = frame.probability_up.ge(.5)
    frame["actual_usd"] = pd.to_numeric(frame.actual_usd)
    verified = frame.actual_usd.notna()
    frame["outcome_up"] = frame.actual_usd.gt(frame.reference_usd).where(verified)
    frame["status"] = np.select(
        [verified & frame.direction_up.eq(frame.outcome_up), verified, frame.resolved_at.notna()],
        ["Correct", "Incorrect", "Unverifiable"], default="Pending",
    )
    frame["price_error_usd"] = frame.predicted_usd.sub(frame.actual_usd)
    return frame


def comparison(frame):
    scored = frame.loc[frame.actual_usd.notna()]
    if scored.empty:
        return pd.DataFrame(columns=["Accuracy", "Brier", "Price MAE (USD)", "Price RMSE (USD)"])
    result = {}
    for label, probability, price in (
        ("Oracle", scored.probability_up, scored.predicted_usd),
        ("Historical base rate + last price", scored.base_rate_up, scored.reference_usd),
        ("No change", pd.Series(0., index=scored.index), scored.reference_usd),
    ):
        error = price - scored.actual_usd
        result[label] = {
            "Accuracy": probability.ge(.5).eq(scored.outcome_up).mean(),
            "Brier": probability.sub(scored.outcome_up).pow(2).mean(),
            "Price MAE (USD)": error.abs().mean(),
            "Price RMSE (USD)": np.sqrt(error.pow(2).mean()),
        }
    return pd.DataFrame.from_dict(result, orient="index")


def calibration(scored):
    if scored.empty:
        return pd.DataFrame(columns=["Average forecast", "Observed up rate", "Forecasts"])
    bins = pd.cut(scored.probability_up, bins=np.linspace(0, 1, 11), include_lowest=True)
    return scored.groupby(bins, observed=True).agg(
        **{"Average forecast": ("probability_up", "mean"),
           "Observed up rate": ("outcome_up", "mean"),
           "Forecasts": ("outcome_up", "size")}
    ).rename_axis("P(up) bin").reset_index().assign(**{"P(up) bin": lambda x: x["P(up) bin"].astype(str)})


def period(frame, now, days):
    return frame if days is None else frame.loc[frame.issued_at >= now - pd.Timedelta(days=days)]


def streak(statuses):
    verified = [status for status in statuses if status in STATUSES[:2]]
    if not verified:
        return "—"
    last = verified[-1]
    count = 0
    for status in reversed(verified):
        if status != last:
            break
        count += 1
    return f"{count} {last.lower()}"


def headline(frame, accuracy_label="Lifetime live accuracy"):
    verified = frame.status.isin(STATUSES[:2])
    left, right = st.columns(2)
    accuracy = frame.loc[verified, "status"].eq("Correct").mean()
    left.metric(accuracy_label, f"{accuracy:.1%}" if verified.any() else "—")
    right.metric("Current streak", streak(frame.status))


def render_performance(frame, failures, asset, now):
    st.markdown(
        '<div class="oracle-hero"><div class="oracle-title">ORACLE PERFORMANCE &amp; '
        'PREDICTION LOG</div><div class="oracle-sub">Coinbase USD · Live forecast record</div></div>',
        unsafe_allow_html=True,
    )
    if frame.empty:
        st.info(f"No live forecasts recorded for {asset} yet.")
    else:
        rows = []
        for name, days in WINDOWS.items():
            sample = period(frame, now, days)
            stats = comparison(sample)
            counts = sample.status.value_counts()
            rows.append({"Window": name, "Total": len(sample), **{status: counts.get(status, 0) for status in STATUSES},
                         "Accuracy": stats.loc["Oracle", "Accuracy"] if not stats.empty else None,
                         "Brier": stats.loc["Oracle", "Brier"] if not stats.empty else None,
                         "Price MAE (USD)": stats.loc["Oracle", "Price MAE (USD)"] if not stats.empty else None})
        headline(frame)
        report = pd.DataFrame(rows).assign(Asset=asset, **{"As of UTC": now.isoformat()})
        st.dataframe(report.drop(columns=["Asset", "As of UTC"]), hide_index=True,
                     column_config={"Accuracy": st.column_config.NumberColumn(format="percent")})
        st.download_button("Export period performance report", report.to_csv(index=False),
                           f"oracle-{asset}-performance-summary.csv", "text/csv")
        choice = st.selectbox("Performance period", tuple(WINDOWS), index=1, key="oracle_perf_window", filter_mode=None)
        selected = period(frame, now, WINDOWS[choice])
        metrics = comparison(selected)
        if not metrics.empty:
            with st.expander("Advanced performance metrics"):
                st.markdown("#### Oracle vs. baselines")
                st.dataframe(metrics.style.format({"Accuracy": "{:.1%}", "Brier": "{:.4f}",
                                                  "Price MAE (USD)": "{:.6g}", "Price RMSE (USD)": "{:.6g}"}))
                st.caption("All methods are scored on the same verified outcomes. Lower Brier and price error are better.")
                scored = selected.loc[selected.actual_usd.notna()].copy()
                st.markdown("#### Confidence calibration")
                st.dataframe(calibration(scored), hide_index=True)
                st.markdown("#### Rolling performance")
                scored["Rolling accuracy"] = scored.status.eq("Correct").rolling(50, min_periods=1).mean()
                scored["Rolling Brier"] = scored.probability_up.sub(scored.outcome_up).pow(2).rolling(
                    50, min_periods=1).mean()
                st.line_chart(scored, x="issued_at", y=["Rolling accuracy", "Rolling Brier"])
                st.caption("Last 50 verified forecasts. Adjacent forecast windows can overlap.")
                versions = {version: {"Verified": len(group), **comparison(group).loc["Oracle"].to_dict()}
                            for version, group in scored.groupby("model_version")}
                st.markdown("#### Model versions")
                st.dataframe(pd.DataFrame.from_dict(versions, orient="index").style.format(
                    {"Accuracy": "{:.1%}", "Brier": "{:.4f}",
                     "Price MAE (USD)": "{:.6g}", "Price RMSE (USD)": "{:.6g}"}))
        st.markdown("#### Prediction history")
        left, right = st.columns(2)
        status = left.selectbox("Status", ["All", "Correct", "Incorrect", "Pending", "Unverifiable"], filter_mode=None)
        search = right.text_input("Search dates, model versions or reasons").strip()
        history = selected if status == "All" else selected.loc[selected.status.eq(status)]
        if search:
            fields = history[["issued_at", "target_at", "model_version", "reason"]].fillna("").astype(str)
            matches = fields.apply(lambda column: column.str.contains(search, case=False, regex=False))
            history = history.loc[matches.any(axis=1)]
        st.dataframe(history.tail(500).iloc[::-1], hide_index=True)
        st.download_button("Export matching predictions CSV", history.to_csv(index=False),
                           f"oracle-{asset}-live-predictions.csv", "text/csv")
    if failures:
        with st.expander("Collection failures and abstentions"):
            events = pd.DataFrame(failures)
            st.dataframe(events, hide_index=True)
            st.download_button("Export collection failures CSV", events.to_csv(index=False),
                               f"oracle-{asset}-collection-failures.csv", "text/csv")

def contract_frame(archive, asset, now):
    return contract_rows_frame(archive.forecasts.values(), archive.settled(), asset, now)


def contract_rows_frame(records, outcomes, asset, now, experimental=False):
    from oracle_quant_adapter import settlement_call

    rows = []
    for forecast in records:
        if forecast["asset"] != asset:
            continue
        result = outcomes.get(forecast["ticker"])
        yes = result["result"] == "yes" if result else None
        probability = forecast["probability_yes"]
        status = ("Correct" if (probability >= .5) == yes else "Incorrect") if result else (
            "Unverifiable" if pd.Timestamp(forecast["close"]) + pd.Timedelta(days=1) <= now else "Pending"
        )
        if result and experimental and settlement_call(probability) == "NEUTRAL":
            status = "Neutral"
        rows.append({**forecast, "issued_at": pd.Timestamp(forecast["as_of"]),
                     "status": status, "official_result": result["result"] if result else None,
                     "settlement_index": result["settlement_index"] if result else None,
                     "settled_at": result.get("settled_at") if result else None,
                     "brier": (probability - yes) ** 2 if result else None})
    return pd.DataFrame(sorted(rows, key=lambda row: row["issued_at"]))


def render_contract_performance(frame, asset, now, group="Validated ML", bounded=False, view=None):
    st.caption(f"{group} · Kalshi contract checkpoints · Verified against official settlement")
    if frame.empty:
        st.info(f"No {group.lower()} forecasts recorded for {asset} yet.")
        return
    statuses = (*STATUSES, "Neutral") if group == "Experimental math" else STATUSES
    if view != "Prediction History":
        headline(frame, "Recorded-window accuracy" if bounded else "Lifetime live accuracy")
        rows = []
        for name, days in WINDOWS.items():
            window = period(frame, now, days)
            counts = window.status.value_counts()
            decided = counts.get("Correct", 0) + counts.get("Incorrect", 0)
            verified = decided + counts.get("Neutral", 0)
            label = "Available records" if bounded and days is None else name
            rows.append({"Window": label, "Total": len(window), **{status: counts.get(status, 0) for status in statuses},
                         "Accuracy": counts.get("Correct", 0) / decided if decided else None,
                         "Directional coverage": decided / verified if verified else None,
                         "Brier": window.brier.mean() if verified else None})
        st.dataframe(pd.DataFrame(rows), hide_index=True,
                     column_config={"Accuracy": st.column_config.NumberColumn(format="percent")})
        verified = frame.loc[frame.official_result.notna()].copy()
        if not verified.empty:
            verified["Correct"] = verified.status.eq("Correct").astype(float).where(verified.status.ne("Neutral"))
            st.subheader("Model and checkpoint performance")
            st.dataframe(verified.groupby(["model_version", "checkpoint"]).agg(
                Verified=("Correct", "size"), Contracts=("ticker", "nunique"), Accuracy=("Correct", "mean"), Brier=("brier", "mean")
            ), column_config={"Accuracy": st.column_config.NumberColumn(format="percent")})
        if not verified.empty:
            target = verified.official_result.eq("yes").astype(int)
            probability = verified.probability_yes.clip(1e-12, 1 - 1e-12)
            st.metric("Verified log loss", f"{(-target * np.log(probability) - (1-target) * np.log1p(-probability)).mean():.4f}")
            bucket = pd.cut(probability, bins=np.linspace(0, 1, 11), include_lowest=True)
            calibration_rows = verified.assign(predicted=probability, actual=target, bucket=bucket)
            st.dataframe(calibration_rows.groupby("bucket", observed=True).agg(
                Count=("actual", "size"), Predicted=("predicted", "mean"), Observed=("actual", "mean")
            ).reset_index().assign(bucket=lambda x: x.bucket.astype(str)), hide_index=True)
            if "market_midpoint" in verified:
                matched = verified.loc[verified.market_midpoint.notna()]
                if not matched.empty:
                    actual = matched.official_result.eq("yes").astype(int)
                    market_brier = (matched.market_midpoint - actual).pow(2).mean()
                    st.caption(f"Matched contracts {len(matched)} · Oracle Brier {matched.brier.mean():.4f} · "
                               f"Kalshi midpoint Brier {market_brier:.4f}")
        if view == "Model Performance":
            return
    st.caption("Unverifiable indicates that Atlas has no verified settlement 24 hours after close. "
               "The status can update if an official result becomes available.")
    st.subheader("Prediction history")
    status = st.selectbox("Status", ("All", *statuses), filter_mode=None)
    query = st.text_input("Search prediction ID, ticker, date or model").strip()
    filtered = frame if status == "All" else frame.loc[frame.status.eq(status)]
    if query:
        fields = filtered[["id", "ticker", "as_of", "model_version"]].astype(str)
        filtered = filtered.loc[fields.apply(lambda column: column.str.contains(query, case=False, regex=False)).any(axis=1)]
    st.dataframe(filtered.tail(500).iloc[::-1], hide_index=True)
    group_slug = group.lower().replace(" ", "-")
    st.download_button("Export matching predictions CSV", filtered.to_csv(index=False),
                       f"oracle-{asset}-{group_slug}.csv", "text/csv")

    verified_export = filtered.loc[filtered.official_result.notna()].rename(columns={
        "checkpoint": "checkpoint_minutes", "close": "close_at", "official_result": "result"})
    fields = ["ticker", "asset", "checkpoint_minutes", "model_version", "issued_at", "close_at",
              "settled_at", "probability_yes", "result", "market_midpoint", "reference_price", "target"]
    if not verified_export.empty:
        st.download_button("Export verified forecasts for probability audit",
                           verified_export.reindex(columns=fields).to_csv(index=False),
                           f"oracle-{asset}-{group_slug}-audit.csv", "text/csv")


@st.cache_data(ttl=30, show_spinner=False)
def history_snapshot(base, token, asset):
    from oracle_history_snapshot import read_snapshot

    return read_snapshot(base, token, asset)


def render_btc_picks(rows, now, checkpoints=()):
    from live_ui import server_opt_in
    from oracle_btc_pick import INTERVAL, spot_history
    from oracle_quant_adapter import LIVE_VERSION
    from oracle_prediction_ui import coinbase_feed
    from oracle_jsonl import utc

    st.subheader("BTC five-minute lock")
    st.caption("Experimental Oracle call · locks between 5:00 and 4:45 remaining. Totals cover up to the latest 192 observed contracts.")
    evaluated = [row for row in rows if row["correct"] is not None]
    correct = sum(row["correct"] for row in evaluated)
    eligible = [row for row in rows if row["pick"] != "Waiting"]
    called = sum(row["pick"] in ("YES", "NO") for row in eligible)
    left, right = st.columns(2)
    left.metric("Settled accuracy", f"{correct / len(evaluated):.1%}" if evaluated else "—")
    right.metric("Pick coverage", f"{called}/{len(eligible)}" if eligible else "—")
    st.caption(f"{correct} correct · {len(evaluated) - correct} incorrect · "
               f"{called - len(evaluated)} awaiting settlement · "
               f"{sum(row['pick'] == 'ABSTAIN' for row in eligible)} abstained · "
               f"{sum(row['pick'] == 'Missed lock' for row in eligible)} missed")
    if not rows:
        st.info("No durable BTC lock records are available yet.")
    spot = {}
    if server_opt_in("ATLAS_COINBASE_AUTHORIZED"):
        if st.toggle("Show Coinbase BTC up/down history"):
            spot = spot_history(coinbase_feed().snapshot("BTC").candles, now)
            st.caption("BTC move uses Coinbase BTC-USD opening and closing prices over the same UTC quarter-hour.")
            if not spot:
                st.info("No complete Coinbase intervals are available.")
    else:
        st.caption("BTC up/down history requires the authorized Coinbase candle feed.")
    benchmark = {(row["ticker"], row["checkpoint"]): row["probability_yes"]
                 for row in checkpoints if row.get("model_version") == LIVE_VERSION
                 and row.get("checkpoint") in (10, 1)}
    table = [{
        "UTC open": utc(row["open"]), "UTC close": utc(row["close"]), "Contract": row["ticker"],
        "Oracle lock": row["pick"], "YES probability": row["probability_yes"],
        "Kalshi result": row["kalshi_result"] or "—", "BTC move": spot.get(utc(row["close"]), "—"),
        "Score": "Correct" if row["correct"] is True else "Incorrect" if row["correct"] is False else "—",
        "10m YES": benchmark.get((row["ticker"], 10)), "1m YES": benchmark.get((row["ticker"], 1)),
        "Locked at": row["recorded_at"], "Official target": row["target"], "Pick ID": row["id"],
        "Model": row["model_version"], "Reason": row["reason"],
    } for row in rows]
    known_closes = {row["UTC close"] for row in table}
    table.extend({"UTC open": close - INTERVAL, "UTC close": close, "BTC move": direction}
                 for close, direction in spot.items() if close not in known_closes)
    if table:
        frame = pd.DataFrame(table).sort_values("UTC close", ascending=False)
        config = {key: st.column_config.NumberColumn(format="percent")
                  for key in ("YES probability", "10m YES", "1m YES") if key in frame}
        st.dataframe(frame, hide_index=True, column_config=config)
        st.download_button("Download BTC history CSV", frame.to_csv(index=False), "atlas-btc-history.csv", "text/csv")


def kalshi_performance(asset, now, view=None):
    from live_ui import server_opt_in
    from market_dashboard import setting
    from oracle_contract_service import archive_path
    from oracle_contract_ui import configured_temporary_research, contract_archive
    from oracle_quant_ui import quant_archive

    st.header("ORACLE PERFORMANCE & PREDICTION LOG")
    group = st.radio("Kalshi prediction records", ["Experimental math", "Validated ML"], horizontal=True)
    experimental = group == "Experimental math"
    records, outcomes, bounded, attempts = [], {}, False, []
    btc_rows, btc_checkpoints, confirmed_rows = [], [], []
    root = archive_path(setting)
    base, token = setting("ATLAS_ORACLE_HISTORY_URL"), setting("ATLAS_ORACLE_HISTORY_TOKEN")
    if root:
        try:
            archive = contract_archive(root)
            journal = quant_archive(root).forecasts if experimental else archive.forecasts
            records, outcomes = journal.values(), archive.settled()
            if asset == "BTC":
                btc_rows = archive.btc_picks.history(outcomes, now)
                confirmed_rows = archive.confirmed_calls.history(outcomes, now)
                btc_checkpoints = records if experimental else quant_archive(root).forecasts.values()
            if experimental and view != "Prediction History":
                attempts = [row for row in quant_archive(root).coverage.values() if row["asset"] == asset]
        except (ValueError, OSError):
            st.warning("Local prediction history is unavailable.")
    elif base and token:
        try:
            data = history_snapshot(base, token, asset)
            btc_rows = data.get("btc_picks", [])
            confirmed_rows = data.get("confirmed_calls", [])
            if asset == "BTC":
                btc_checkpoints = data["models"]["research"]["rows"]
            sample = data["models"]["research" if experimental else "validated"]
            records, outcomes = sample["rows"], sample["outcomes"]
            bounded = True
            st.caption(f"Remote JSONL snapshot · Latest {data['limit']:,} records per model group and asset. Totals cover this window.")
        except (ValueError, OSError, TypeError, KeyError):
            st.warning("Remote prediction history is unavailable. Check the history endpoint and authorization.")
    elif base or token:
        st.warning("Remote history requires both its HTTPS URL and shared token.")
    elif not experimental:
        st.caption("The validated model history needs a local or remote validation archive.")
    if experimental and server_opt_in("ATLAS_QUANT_SHADOW_AUTHORIZED"):
        transient, settled = configured_temporary_research().history(asset)
        if transient:
            bounded = True
            st.warning("Includes temporary records that can disappear when the app restarts.")
            indexed = {row["id"]: row for row in transient}
            indexed.update({row["id"]: row for row in records})
            records = list(indexed.values())
            outcomes = {**settled, **outcomes}
    if asset == "BTC":
        from oracle_confirmed_ui import confirmed_history

        confirmed_history(confirmed_rows)
        if root and view == "Prediction History":
            from oracle_experiment_ui import experiment_panel
            experiment_panel(root, confirmed_rows, now)
        render_btc_picks(btc_rows, now, btc_checkpoints)
    frame = contract_rows_frame(records, outcomes, asset, now, experimental=experimental)
    if experimental and not frame.empty:
        versions = frame.model_version.drop_duplicates().iloc[::-1].tolist()
        version = st.selectbox("Research model version", versions, filter_mode=None)
        frame = frame.loc[frame.model_version.eq(version)]
        attempts = [row for row in attempts if row["model_version"] == version]
    if attempts and view != "Prediction History":
        issued = set(frame["id"]) if not frame.empty else set()
        missing = {row["id"] for row in attempts} - issued
        st.caption(f"Recorded abstentions · {len(missing)} checkpoints without an issued forecast")
    render_contract_performance(frame, asset, now, group, bounded, view)


def performance_panel(asset, mode):
    import psycopg

    from oracle_prediction_ui import configured_storage, prediction_log
    from oracle_storage import storage_problem

    now = pd.Timestamp.now(tz="UTC")
    st.button("Refresh prediction log")
    if mode == "Kalshi contract":
        kalshi_performance(asset, now)
        return
    try:
        config = configured_storage()
        if config:
            log = prediction_log(config)
            render_performance(performance_frame(log.history(asset)), log.failures(asset), asset, now)
            return
    except (psycopg.Error, OSError, ValueError) as error:
        st.error(storage_problem(error))
        return
    st.info("Coinbase prediction history requires a persistent ledger.")
