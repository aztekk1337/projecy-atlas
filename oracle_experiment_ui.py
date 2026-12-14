"""Display bounded strict decision diagnostics and separate server paper research."""
from collections import Counter
from datetime import datetime, timezone
import pandas as pd
import streamlit as st
from oracle_sql_archive import SqlArchive, journal
from oracle_scalp_research import score_scalps


def experiment_panel(root, confirmed, now):
    st.subheader("Oracle decision diagnostics")
    st.caption("Actual strict confirmation observations, grouped by minute. One primary reason per observation; no retroactive explanations for old contracts. Latest 2,880 recorded minute buckets.")
    try:
        if isinstance(root, SqlArchive):
            decisions, trades = root.experiment_view()
        else:
            decisions = journal(root, "confirmed-btc-decisions.jsonl").values()[-2880:]
            entries = journal(root, "btc-scalp-entries.jsonl").values()[-192:]
            exits = {r["ticker"]: r for r in journal(root, "btc-scalp-exits.jsonl").values()}
            outcomes = {r["ticker"]: r for r in journal(root, "kalshi-settlements.jsonl").values()}
            trades = [{"entry": e, "exit": exits.get(e["ticker"]), "settlement": outcomes.get(e["ticker"])} for e in entries]
    except (OSError, ValueError, TypeError, KeyError):
        st.warning("Research archive unavailable; no new results can be verified.")
        return
    counts = Counter()
    for row in decisions:
        counts.update(row["counts"])
    if counts:
        columns = st.columns(3)
        columns[0].metric("Observations", sum(counts.values()))
        columns[1].metric("Contracts observed", len({r["ticker"] for r in decisions if r["ticker"] != "NO_VERIFIED_CONTRACT"}))
        minutes = {r["minute"] for r in decisions}
        columns[2].metric("Missing logged minutes", max(minutes)-min(minutes)+1-len(minutes))
        st.caption("Missing minutes within the recorded span can reflect collector downtime, failed writes, or dropped samples.")
        st.dataframe(pd.DataFrame(counts.most_common(), columns=["Primary reason", "Observations"]), hide_index=True)
        frame = pd.DataFrame([{"Contract": r["ticker"], "Minute UTC": datetime.fromtimestamp(r["minute"]*60, timezone.utc).isoformat(),
                               "Reason": reason, "Observations": count}
                              for r in sorted(decisions, key=lambda r: r["minute"], reverse=True) for reason, count in r["counts"].items()])
        st.download_button("Download decision diagnostics CSV", frame.to_csv(index=False), "atlas-decision-diagnostics.csv", "text/csv")
    else:
        st.info("Logging begins with the next completed collector minute. Old no-trade rows cannot be reconstructed.")
    st.subheader("Server shadow paper · Late scalp v1")
    st.caption("Separate BTC-only experimental strategy, one hypothetical contract per window. Runs while the authorized server collector is active. Not your browser paper wallet; no orders are placed.")
    st.caption("Entry 75–300s remaining; 65% dual-model confidence, ≥1¢ estimated edge, five seconds sustained. Exit: 20% profit/loss, 10-point trailing retracement after 15% gain, sustained reversal, or 30s remaining. Trailing peak is in memory until restart.")
    rows = score_scalps([t["entry"] for t in trades], {t["entry"]["ticker"]: t["exit"] for t in trades if t["exit"]},
                        {t["entry"]["ticker"]: t["settlement"] for t in trades if t["settlement"]}, now)
    closed = [r for r in rows if r["paper_pnl"] is not None]
    benchmark = [r for r in confirmed if r.get("paper_pnl") is not None]
    compare = []
    for label, finished in [("Strict confirmed · settlement", benchmark), ("Late scalp · managed exits", closed)]:
        pnls = [r["paper_pnl"] for r in finished]
        compare.append({"Strategy": label, "Closed": len(pnls), "Profitable": sum(x > 0 for x in pnls),
                        "Net P&L (1 contract each)": round(sum(pnls), 2),
                        "Mean P&L per trade": round(sum(pnls)/len(pnls), 4) if pnls else None})
    st.dataframe(pd.DataFrame(compare), hide_index=True)
    st.caption("Descriptive comparison of observed trades, not an equal-window backtest. Fees estimated; displayed quotes do not guarantee fills.")
    if rows:
        frame = pd.DataFrame([{"Contract": r["ticker"], "Side": r["pick"], "Entry UTC": r["recorded_at"],
                               "Confidence": r["confidence"], "Entry": r["entry_ask"], "Entry fee": r["fee_estimate"],
                               "Exit": r["exit_price"], "Exit reason": r["exit_reason"], "Paper P&L": r["paper_pnl"]} for r in rows])
        st.dataframe(frame, hide_index=True)
        st.download_button("Download scalp research CSV", frame.to_csv(index=False), "atlas-scalp-research.csv", "text/csv")
    else:
        st.info("Waiting for a qualifying late-window observation. No forced trades.")
