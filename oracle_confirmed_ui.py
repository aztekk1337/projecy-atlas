"""Display the durable confirmation journal; never create a call from the browser."""
import pandas as pd
import streamlit as st

from oracle_confirmed_calls import CUTOFF, MIN_OBSERVATION
from oracle_jsonl import utc


def call_snapshot(terms, now):
    """Read only the durable journal. A live forecast is never a locked call."""
    from oracle_contract_service import archive_path
    from oracle_contract_ui import contract_archive
    from oracle_sql_archive import SqlArchive
    from oracle_live_archive import live_archive
    from oracle_quant_adapter import LIVE_VERSION
    from oracle_confirmed_calls import score_history
    from oracle_performance import history_snapshot
    from market_dashboard import setting

    if terms is None:
        return {"label": "WAITING", "detail": "Verified market terms unavailable."}
    root = archive_path(setting)
    base, token = setting("ATLAS_ORACLE_HISTORY_URL"), setting("ATLAS_ORACLE_HISTORY_TOKEN")
    remote = False
    try:
        if isinstance(root, SqlArchive):
            status, data = live_archive(root, terms.ticker, LIVE_VERSION)
            if data is None:
                return {"label": "WAITING" if status == "loading" else "UNAVAILABLE",
                        "detail": "Syncing confirmed calls…" if status == "loading" else "Confirmed call journal unavailable."}
            records = data["contracts"]
            rows = score_history([r["contract"] for r in records],
                                 {r["contract"]["ticker"]: r["call"] for r in records if r["call"]},
                                 {r["contract"]["ticker"]: r["settlement"] for r in records if r["settlement"]}, now)
        elif root:
            archive = contract_archive(root)
            rows = archive.confirmed_calls.history(archive.settled(), now)
        elif base and token:
            snapshot = history_snapshot(base, token, "BTC")
            if "confirmed_calls" not in snapshot:
                return {"label": "UNAVAILABLE", "detail": "Collector update required."}
            rows = snapshot["confirmed_calls"]
            remote = True
        else:
            return {"label": "UNAVAILABLE", "detail": "Durable collector history required."}
        row = next((item for item in rows if item["ticker"] == terms.ticker), None)
        result = {"recent": [item["correct"] for item in rows if item.get("correct") is not None][-8:],
                  "remote": remote}
        if not row:
            return {**result, "label": "WAITING", "detail": "No collector observation yet."}
        if row["pick"] in ("YES", "NO"):
            side = row["pick"]
            return {**result, "label": "UP" if side == "YES" else "DOWN", "side": side,
                    "confidence": row["confidence"], "entry": row["entry_ask"], "edge": row["edge_estimate"],
                    "ticker": row["ticker"], "recorded_at": utc(row["recorded_at"]).isoformat(),
                    "detail": f"Locked {utc(row['recorded_at']):%H:%M:%S} UTC · paper only"}
        if now < terms.opened + MIN_OBSERVATION:
            return {**result, "label": "OBSERVING", "detail": "First minute · no call yet"}
        if now >= terms.closes - CUTOFF:
            return {**result, "label": "NO TRADE", "detail": "No call recorded before cutoff"}
        return {**result, "label": "CONFIRMING", "detail": "Waiting for sustained evidence"}
    except (OSError, ValueError, TypeError, KeyError):
        return {"label": "UNAVAILABLE", "detail": "Confirmed call journal unavailable."}


def live_call_panel(terms, now, ticks):
    snapshot = call_snapshot(terms, now)
    st.markdown("### ORACLE · Confirmed call")
    st.caption("Experimental BTC research · paper only · one immutable call per contract")
    if snapshot.get("side"):
        st.markdown(f"## {snapshot['label']} · LOCKED")
        a, b, c = st.columns(3)
        a.metric("Model estimate (unvalidated)", f"{snapshot['confidence']:.1%}")
        b.metric("Paper entry ask", f"{snapshot['entry'] * 100:.1f}¢")
        c.metric("Est. edge / contract", f"{snapshot['edge'] * 100:+.1f}¢")
        st.caption(snapshot["detail"])
    else:
        st.info(snapshot["detail"])
    if snapshot.get("remote"):
        st.caption("Remote journal refreshes approximately every 30 seconds.")
    if snapshot.get("recent"):
        st.caption("Latest settled confirmation calls: " + "  ".join("✓" if item else "✗" for item in snapshot["recent"]))


def confirmed_history(rows):
    st.subheader("Confirmed BTC calls")
    st.caption("Separate from the five-minute experiment. Latest 192 observed windows; paper P&L assumes one contract at recorded ask plus estimated general fee, not a verified fill.")
    settled = [row for row in rows if row.get("correct") is not None]
    wins = sum(row["correct"] for row in settled)
    a, b, c = st.columns(3)
    a.metric("Settled calls", len(settled))
    b.metric("Observed accuracy", f"{wins / len(settled):.1%}" if settled else "—")
    c.metric("Simulated P&L", f"${sum(row['paper_pnl'] for row in settled):+.2f}" if settled else "—")
    st.caption(f"{wins} wins · {len(settled) - wins} losses · {sum(r['pick'] == 'NO TRADE' for r in rows)} no confirmed call")
    if rows:
        frame = pd.DataFrame([{ "Contract": r["ticker"], "Close UTC": r["close"], "Call": r["pick"],
            "Locked UTC": r.get("recorded_at"), "Estimate": r.get("confidence"), "Entry ask": r.get("entry_ask"),
            "Estimated fee": r.get("fee_estimate"), "Estimated edge": r.get("edge_estimate"),
            "Result": r.get("kalshi_result"), "Paper P&L": r.get("paper_pnl")} for r in reversed(rows)])
        st.dataframe(frame, hide_index=True)
        st.download_button("Download confirmation history CSV", frame.to_csv(index=False),
                           "atlas-confirmed-calls.csv", "text/csv")
    else:
        st.info("No confirmed-call history available yet.")
