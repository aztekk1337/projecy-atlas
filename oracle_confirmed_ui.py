"""Display the durable confirmation journal; never create a call from the browser."""
import pandas as pd
import streamlit as st

from oracle_confirmed_calls import CUTOFF, HOLD_SECONDS, MIN_OBSERVATION, MIN_CONFIDENCE, MIN_EDGE
from oracle_jsonl import utc


def live_call_panel(terms, now, ticks):
    from oracle_contract_service import archive_path
    from oracle_contract_ui import contract_archive
    from oracle_performance import history_snapshot
    from market_dashboard import setting

    st.markdown("### ORACLE · Confirmed call")
    st.caption("Experimental BTC research · paper only · one immutable call per contract")
    if terms is None:
        st.info("Waiting for verified market terms.")
        return
    root = archive_path(setting)
    base, token = setting("ATLAS_ORACLE_HISTORY_URL"), setting("ATLAS_ORACLE_HISTORY_TOKEN")
    try:
        if root:
            archive = contract_archive(root)
            rows = archive.confirmed_calls.history(archive.settled(), now)
        elif base and token:
            snapshot = history_snapshot(base, token, "BTC")
            if "confirmed_calls" not in snapshot:
                st.info("Collector has not been upgraded to confirmed calls.")
                return
            rows = snapshot["confirmed_calls"]
            st.caption("Remote journal refreshes approximately every 30 seconds.")
        else:
            st.info("Confirmation requires an active collector and durable JSONL history.")
            return
    except (OSError, ValueError, TypeError, KeyError):
        st.warning("Confirmed call journal unavailable. No call can be verified.")
        return
    row = next((item for item in rows if item["ticker"] == terms.ticker), None)
    if not row:
        st.info("No collector observation for this contract yet.")
    elif row["pick"] in ("YES", "NO"):
        side = row["pick"]
        st.markdown(f"## {':green[▲ UP]' if side == 'YES' else ':red[▼ DOWN]'} · LOCKED")
        a, b, c = st.columns(3)
        a.metric("Model estimate (unvalidated)", f"{row['confidence']:.1%}")
        b.metric("Paper entry ask", f"{row['entry_ask'] * 100:.1f}¢")
        c.metric("Est. edge / contract", f"{row['edge_estimate'] * 100:+.1f}¢")
        st.caption(f"Locked {utc(row['recorded_at']):%H:%M:%S} UTC · {row['confirmation_seconds']:.0f}s of confirmation · "
                   f"assumed fee {row['fee_estimate'] * 100:.1f}¢ · not an executed trade.")
        if ticks:
            tick = ticks[-1]
            at = now.timestamp()
            if at - 3 <= tick["source_ms"] / 1000 <= tick["received"] <= at:
                price = float(tick["price"])
                delta = price - float(terms.target)
                favorable = delta >= 0 if side == "YES" else delta < 0
                st.caption(f"{'Favorable' if favorable else 'Unfavorable'} live index position · "
                           f"{delta:+,.2f} USD versus strike. Final outcome uses official settlement average.")
    elif now < terms.opened + MIN_OBSERVATION:
        st.info("Observing the first minute; no call yet.")
    elif now >= terms.closes - CUTOFF:
        st.info("NO TRADE · No confirmed call recorded before the cutoff.")
    else:
        st.info("WAITING FOR CONFIRMATION · No official call yet.")
        st.caption(f"Requires {HOLD_SECONDS}s sustained agreement, ≥{MIN_CONFIDENCE:.0%} model estimate, "
                   f"≥{MIN_EDGE:.0%} estimated net edge and fresh quotes; never forces a call.")
    settled = [item for item in rows if item.get("correct") is not None][-12:]
    if settled:
        st.caption("Latest settled confirmation calls: " + "  ".join("✓" if item["correct"] else "✗" for item in settled))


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
