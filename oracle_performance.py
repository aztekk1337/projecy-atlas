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


def headline(frame):
    verified = frame.status.isin(STATUSES[:2])
    left, right = st.columns(2)
    accuracy = frame.loc[verified, "status"].eq("Correct").mean()
    left.metric("Lifetime live accuracy", f"{accuracy:.1%}" if verified.any() else "—")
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
        choice = st.selectbox("Performance period", tuple(WINDOWS), index=1, key="oracle_perf_window")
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
        status = left.selectbox("Status", ["All", "Correct", "Incorrect", "Pending", "Unverifiable"])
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
    outcomes = archive.settled()
    rows = []
    for forecast in archive.forecasts.values():
        if forecast["asset"] != asset:
            continue
        result = outcomes.get(forecast["ticker"])
        yes = result["result"] == "yes" if result else None
        probability = forecast["probability_yes"]
        status = ("Correct" if (probability >= .5) == yes else "Incorrect") if result else (
            "Unverifiable" if pd.Timestamp(forecast["close"]) + pd.Timedelta(days=1) <= now else "Pending"
        )
        rows.append({**forecast, "issued_at": pd.Timestamp(forecast["as_of"]),
                     "status": status, "official_result": result["result"] if result else None,
                     "settlement_index": result["settlement_index"] if result else None,
                     "brier": (probability - yes) ** 2 if result else None})
    return pd.DataFrame(sorted(rows, key=lambda row: row["issued_at"]))


def render_contract_performance(frame, asset, now):
    st.header("ORACLE PERFORMANCE & PREDICTION LOG")
    st.caption("Kalshi contract checkpoints · Verified against official settlement")
    if frame.empty:
        st.info(f"No Kalshi contract forecasts recorded for {asset} yet.")
        return
    headline(frame)
    rows = []
    for name, days in WINDOWS.items():
        window = period(frame, now, days)
        counts = window.status.value_counts()
        verified = counts.get("Correct", 0) + counts.get("Incorrect", 0)
        rows.append({"Window": name, "Total": len(window), **{status: counts.get(status, 0) for status in STATUSES},
                     "Accuracy": counts.get("Correct", 0) / verified if verified else None,
                     "Brier": window.brier.mean() if verified else None})
    st.dataframe(pd.DataFrame(rows), hide_index=True,
                 column_config={"Accuracy": st.column_config.NumberColumn(format="percent")})
    verified = frame.loc[frame.status.isin(STATUSES[:2])].copy()
    if not verified.empty:
        verified["Correct"] = verified.status.eq("Correct")
        st.subheader("Model and checkpoint performance")
        st.dataframe(verified.groupby(["model_version", "checkpoint"]).agg(
            Verified=("Correct", "size"), Accuracy=("Correct", "mean"), Brier=("brier", "mean")
        ), column_config={"Accuracy": st.column_config.NumberColumn(format="percent")})
    st.caption("Unverifiable indicates that Atlas has no verified settlement 24 hours after close. "
               "The status can update if an official result becomes available.")
    st.subheader("Prediction history")
    status = st.selectbox("Status", ("All", *STATUSES))
    query = st.text_input("Search prediction ID, ticker, date or model").strip()
    filtered = frame if status == "All" else frame.loc[frame.status.eq(status)]
    if query:
        fields = filtered[["id", "ticker", "as_of", "model_version"]].astype(str)
        filtered = filtered.loc[fields.apply(lambda column: column.str.contains(query, case=False, regex=False)).any(axis=1)]
    st.dataframe(filtered.tail(500).iloc[::-1], hide_index=True)
    st.download_button("Export matching predictions CSV", filtered.to_csv(index=False),
                       f"oracle-{asset}-kalshi-predictions.csv", "text/csv")


def performance_panel(asset, mode):
    import psycopg

    from market_dashboard import setting
    from oracle_contract_service import archive_path
    from oracle_contract_ui import contract_archive
    from oracle_prediction_ui import configured_storage, prediction_log
    from oracle_storage import storage_problem

    now = pd.Timestamp.now(tz="UTC")
    st.button("Refresh prediction log")
    try:
        if mode == "Kalshi contract":
            root = archive_path(setting)
            if root:
                render_contract_performance(contract_frame(contract_archive(root), asset, now), asset, now)
                return
        else:
            config = configured_storage()
            if config:
                log = prediction_log(config)
                render_performance(performance_frame(log.history(asset)), log.failures(asset), asset, now)
                return
    except (psycopg.Error, OSError, ValueError) as error:
        st.error(storage_problem(error))
        return
    st.info("Prediction log requires a persistent writable ATLAS_ORACLE_DATA_DIR.")
