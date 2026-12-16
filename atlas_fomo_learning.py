"""Bounded walk-forward comparison of three paper exit rules. No order interface."""
from datetime import datetime
from statistics import mean

import bloodhunt_engine as paper

VERSION = 1
NAMES = ("baseline", "quick", "longer")
LABELS = {"baseline": "Baseline · up to 6h", "quick": "Quick · up to 20m",
          "longer": "Longer · up to 24h", "skip": "Skip"}
MAX_PENDING = 4
MAX_COMPLETE = 180
MAX_SEEN = 360
MAX_CENSORED_SHARE = .25
MAX_GAP = 180  # seconds; do not score a missed window as a completed exit
MIN_TRAIN, MIN_VALIDATE = 30, 15


def book(state):
    return state.setdefault("horizon_lab", {"version": VERSION, "pending": {},
                                            "rows": [], "gaps": 0})


def cohort(pool):
    # Compare like with like using only information known at entry.
    return "deeper pool" if pool["liquidity"] >= 100_000 and pool["age_minutes"] >= 60 else "early pool"


def exit_rule(position, net_return, minutes):
    """Fixed hard loss/timeout guardrails; a price gap can exceed the stop."""
    profile = position.get("profile", "baseline")
    if net_return <= -paper.STOP:
        return "Loss limit"
    if profile == "longer":
        peak = max(position.get("peak", 0), net_return)
        position["peak"] = peak
        if peak >= .15 and net_return <= peak - .10:
            return "Trailing exit"
        return "Time limit" if minutes >= 1440 else None
    target, cap = (.12, 20) if profile == "quick" else (paper.TARGET, paper.MAX_HOLD_MINUTES)
    if net_return >= target:
        return "Gain target"
    return "Time limit" if minutes >= cap else None


def _edge_rows(lab, group, now):
    stamp = now.isoformat()
    rows = [row for row in lab["rows"] if row["cohort"] == group and row["ready"] < stamp]
    ordered = sorted(rows, key=lambda row: row["opened"])
    if len(ordered) < MIN_TRAIN + MIN_VALIDATE:
        return None
    warm, held = ordered[:-MIN_VALIDATE], ordered[-MIN_VALIDATE:]
    # Purge overlapping outcomes from training, even if they are available now.
    train = [r for r in warm if r["ready"] < held[0]["opened"]]
    if len(train) < MIN_TRAIN:
        return None
    return train, held


def choose(lab, group, now):
    """Use completed earlier samples only. No promotion on a single lucky move."""
    completed = sum(row["cohort"] == group for row in lab["rows"])
    censored = lab.get("censored", {}).get(group, 0)
    if censored and censored / (completed + censored) > MAX_CENSORED_SHARE:
        return "baseline", "Too many missed or impaired quote windows"
    candidates = _edge_rows(lab, group, now)
    if not candidates:
        return "baseline", "Gathering matched evidence"
    train, held = candidates

    def returns(rows, name):
        return [min(1., max(-1., r["returns"][name])) for r in rows]

    def strength(rows, name):
        values, base = returns(rows, name), returns(rows, "baseline")
        edges = [value - prior for value, prior in zip(values, base)]
        return mean(values), mean(edges), sum(edge > 0 for edge in edges) / len(edges)

    # Require evidence that even the baseline loses before learning to abstain.
    if all(mean(returns(rows, name)) <= -.02 for rows in (train, held) for name in NAMES):
        return "skip", "All exit rules lost after estimated costs in both samples"
    # Select on training first; the later sample can reject, not choose a runner-up.
    scores = {name: strength(train, name) for name in NAMES[1:]}
    best = max(scores, key=lambda name: scores[name][1])
    if all(net >= .01 and edge >= .02 and win >= .60
           for net, edge, win in (scores[best], strength(held, best))):
        return best, "Beat baseline after estimated costs in both samples"
    return "baseline", "No tested horizon cleared the evidence gate"


def refresh(lab, quotes, now):
    """Update matched simulations from the same marks. Drop gaps, never invent fills."""
    for key, episode in list(lab["pending"].items()):
        elapsed_gap = (now - datetime.fromisoformat(episode["last"])).total_seconds()
        if elapsed_gap > MAX_GAP:
            del lab["pending"][key]
            lab["gaps"] += 1
            censored = lab.setdefault("censored", {})
            group = episode["cohort"]
            censored[group] = censored.get(group, 0) + 1
            continue
        q = quotes.get(key)
        if (not q or not all(paper.numeric(q.get(name)) for name in ("price", "liquidity", "sells"))
                or q["price"] <= 0 or q["liquidity"] < 10000 or q["sells"] < 1):
            continue
        episode["last"] = now.isoformat()
        net_return = ((1 - paper.FEE) ** 2 * (1 - paper.SLIPPAGE) * q["price"]
                      / ((1 + paper.SLIPPAGE) * episode["entry"]) - 1)
        if not paper.numeric(net_return):
            continue
        minutes = (now - datetime.fromisoformat(episode["opened"])).total_seconds() / 60
        for profile in NAMES:
            if profile not in episode["returns"] and exit_rule(episode["exits"][profile], net_return, minutes):
                episode["returns"][profile] = net_return
        if len(episode["returns"]) == len(NAMES):
            lab["rows"].append({k: episode[k] for k in ("mint", "opened", "cohort", "returns")}
                               | {"ready": now.isoformat()})
            del lab["rows"][:-MAX_COMPLETE]
            del lab["pending"][key]


def enroll(lab, pool, quote, now, *, already_traded=False):
    mint = pool["token"]
    seen = lab.setdefault("seen", [])
    if (already_traded or len(lab["pending"]) >= MAX_PENDING or mint in seen or
            any(row["mint"] == mint for row in (*lab["pending"].values(), *lab["rows"]))):
        return
    seen.append(mint)
    del seen[:-MAX_SEEN]
    lab["pending"][pool["id"]] = {
        "pool": {k: pool[k] for k in ("id", "network", "address", "token")},
        "mint": mint, "opened": now.isoformat(), "last": now.isoformat(),
        "entry": quote["price"], "cohort": cohort(pool), "returns": {},
        "exits": {profile: {"profile": profile} for profile in NAMES},
    }
