"""Matched scoring of archived settlement probabilities against official outcomes."""

from oracle_jsonl import utc
from oracle_quant_validation import compare


def matched_scorecard(rows, outcomes, cutoff, corrections=None, min_contracts=100):
    """Corrections, when supplied, must be frozen estimates from a later holdout."""
    student_pairs = []
    correction_pairs = []
    seen = set()
    for row in sorted(rows, key=lambda item: utc(item["as_of"])):
        ticker = row["ticker"]
        outcome = outcomes.get(ticker)
        if ticker in seen or not outcome or outcome.get("source") != "Kalshi finalized market REST":
            continue
        at, close, resolved = map(utc, (row["as_of"], row["close"], outcome["settled_at"]))
        if not cutoff <= at < close <= resolved or utc(outcome["close"]) != close:
            continue
        if outcome["result"] not in ("yes", "no"):
            continue
        gaussian = row.get("probability_yes")
        student = (row.get("simulation") or {}).get("probability_yes")
        if not all(isinstance(p, (float, int)) and 0 <= p <= 1 for p in (gaussian, student)):
            continue
        seen.add(ticker)
        correction = corrections.get((ticker, at)) if corrections is not None else None
        if corrections is not None and correction is None:
            continue
        pair = {"ticker": ticker, "as_of": at.timestamp(), "close": close.timestamp(),
                "settled_at": resolved.timestamp(), "outcome": int(outcome["result"] == "yes")}
        student_pairs.append(dict(pair, candidate=student, baseline=gaussian))
        if corrections is not None:
            correction_pairs.append(dict(pair, candidate=correction, baseline=gaussian))
    result = {"student_t_vs_gaussian": compare(student_pairs, min_contracts=min_contracts)}
    if corrections is not None:
        result["correction_vs_gaussian"] = compare(correction_pairs, min_contracts=min_contracts)
        result["correction_vs_student_t"] = compare(
            [dict(correction, baseline=student["candidate"])
             for correction, student in zip(correction_pairs, student_pairs)],
            min_contracts=min_contracts)
    return result
