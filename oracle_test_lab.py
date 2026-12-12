"""Read-only test reports. The public dashboard never starts CPU-heavy benchmarks."""

import json
from pathlib import Path

import pandas as pd
import streamlit as st

from market_dashboard import setting

SYNTHETIC = Path(__file__).resolve().parent / "static/oracle/adaptive-stress-summary.json"


@st.cache_data(ttl=60, show_spinner=False)
def load_report(path, kind):
    try:
        with Path(path).open("rb") as stream:
            content = stream.read(2_000_001)
        if len(content) <= 2_000_000:
            result = json.loads(content)
            if isinstance(result, dict) and result.get("kind") == kind:
                return result
    except (OSError, ValueError):
        pass
    return None


def test_lab(asset):
    st.header("Oracle Test Lab")
    source = st.radio("Benchmark data", ["Synthetic stress test", "Finalized Kalshi holdout"], horizontal=True)
    if source == "Synthetic stress test":
        report = load_report(SYNTHETIC, "synthetic")
        if not report:
            st.info("No synthetic report is available.")
            return
        st.metric("Simulated contracts", f"{report['simulated_contracts']:,}")
        st.caption(f"Reproducible synthetic paths · seed {report['seed']} · separate fit and holdout")
        st.info("Synthetic scores measure behavior under the test generator. Real-market accuracy is evaluated separately.")
        checkpoints = report["checkpoints"]
        level = st.selectbox("Time remaining (seconds)", list(checkpoints))
        checkpoint = checkpoints[level]
        st.caption(f"{checkpoint['eligible']:,} scored of {checkpoint['attempted']:,} attempted · "
                   f"{checkpoint['coverage']:.1%} coverage")
        regime = st.selectbox("Scenario", ["All", *checkpoint["by_scenario"]])
        models = checkpoint["models"] if regime == "All" else checkpoint["by_scenario"][regime]
        st.dataframe(pd.DataFrame([{"Model": name.replace("_", " "),
                                   **{k: v for k, v in row.items() if k != "calibration"}}
                                  for name, row in models.items()]), hide_index=True)
        if regime == "All":
            with st.expander("Gaussian calibration"):
                st.dataframe(pd.DataFrame(models["gaussian"]["calibration"]), hide_index=True)
        if report.get("reversal_stress"):
            with st.expander("Synthetic reversal confirmation"):
                reversal = report["reversal_stress"]
                st.caption(f"Separate paths: {reversal['simulated_paths']:,} · Target: ten opposite-band readings")
                st.dataframe(pd.DataFrame.from_dict(reversal["holdout"], orient="index"), width="stretch")
        st.caption("Kalshi midpoint and models that require licensed market inputs are evaluated using real archived observations.")
    else:
        configured = setting("ATLAS_ORACLE_ADAPTIVE_REPORT_DIR")
        report = load_report(Path(configured) / f"{asset}.json", "finalized") if configured else None
        if not report or not report.get("real_contracts"):
            st.metric("Real contracts evaluated", 0)
            st.info("No finalized holdout report is loaded for this asset.")
            return
        st.metric("Real contracts evaluated", report["real_contracts"])
        st.caption(f"{asset} · Holdout begins {report['holdout_start']}")
        checkpoints = report["settlement"]
        level = st.selectbox("Settlement checkpoint (minutes)", list(checkpoints))
        checkpoint = checkpoints[level]
        scorecard = checkpoint.get("apex", {}).get("matched_scorecard") or checkpoint.get("matched_scorecard")
        if scorecard:
            st.subheader("Matched settlement scorecard")
            st.caption("Models are scored on the same finalized contracts at this checkpoint. Lower Brier score and log loss are better.")
            labels = {"student_t_vs_gaussian": "Student-t vs Gaussian",
                      "correction_vs_gaussian": "Residual correction vs Gaussian",
                      "correction_vs_student_t": "Residual correction vs Student-t"}
            st.dataframe(pd.DataFrame([
                {"Comparison": labels[key], "Contracts": score["n"],
                 "Candidate Brier": score.get("candidate_brier"),
                 "Baseline Brier": score.get("baseline_brier"),
                 "Candidate log loss": score.get("candidate_logloss"),
                 "Baseline log loss": score.get("baseline_logloss"),
                 "Status": ("Scored" if "candidate_brier" in score else "Insufficient sample")}
                for key, score in scorecard.items()
            ]), hide_index=True)
            if "correction_vs_gaussian" not in scorecard:
                st.caption("The residual correction needs separate historical training, calibration and holdout samples.")
        with st.expander("Detailed checkpoint results"):
            st.json(checkpoint, expanded=1)
        with st.expander("Reversal evaluation"):
            st.json(report.get("reversal", []), expanded=1)
            if "leviathan_reversal" in report:
                st.caption("Leviathan volume ablation · Matched holdout")
                st.json(report["leviathan_reversal"], expanded=1)
            if "microflow_reversal" in report:
                st.caption("Micro-Flow reversal ablation · Matched holdout")
                st.json(report["microflow_reversal"], expanded=1)
        st.caption("Research results require independent review before model promotion.")
