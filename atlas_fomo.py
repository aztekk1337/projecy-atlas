"""Solana pool discovery & momentum research. Public reads and paper fills only."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.client import HTTPException
import re

import atlas_fomo_learning as learning
import bloodhunt_data as data
import bloodhunt_engine as paper

INTERVAL = 60
SOURCES = {"New": "new_pools", "Trending": "trending_pools", "PumpSwap": "dexes/pumpswap/pools"}
ADDRESS = re.compile(r"[1-9A-HJ-NP-Za-km-z]{32,44}")
WATCH_LIMIT = 30
CHECK_LIMIT = 4


def utc_now():
    return datetime.now(timezone.utc)


def parse_pool(row, now):
    """Keep the base mint and pair separate; never match on a display symbol."""
    p = data.normalize(row, now)
    if not p or p["network"] != "solana" or p["age_minutes"] < 0:
        return None
    rel = row["relationships"]
    if (not ADDRESS.fullmatch(p["address"]) or not ADDRESS.fullmatch(p["token"])
            or row["id"] != "solana_" + p["address"]
            or rel["base_token"]["data"]["id"] != "solana_" + p["token"]):
        return None
    attrs = row["attributes"]
    tx = attrs.get("transactions", {}).get("m5") or {}
    dex = rel.get("dex", {}).get("data", {}).get("id")
    # Venue / mint suffix are discovery hints, not verified token categories.
    p["pump"] = dex in ("pumpswap", "pump-fun", "pump_fun") or p["token"].endswith("pump")
    p["move"] = data.number(attrs.get("price_change_percentage", {}).get("m5"))
    p["v5"] = data.number(attrs.get("volume_usd", {}).get("m5"))
    p["b5"], p["s5"] = data.number(tx.get("buys")), data.number(tx.get("sells"))
    p["share"] = p["burst"] = None
    if p["b5"] is not None and p["s5"] is not None and p["b5"] >= 0 and p["s5"] >= 0:
        total = p["b5"] + p["s5"]
        if total:
            p["share"] = p["b5"] / total
    # Compare dollars per minute, excluding the latest five from the baseline.
    prior_minutes = min(60, p["age_minutes"]) - 5
    if (prior_minutes >= 5 and p["volume"] is not None and p["v5"] is not None
            and p["volume"] > p["v5"] >= 0):
        ratio = (p["v5"] / 5) / ((p["volume"] - p["v5"]) / prior_minutes)
        p["burst"] = ratio if paper.numeric(ratio) else None
    return p


def discover(watch=(), *, read=data.get, clock=utc_now):
    """One page per source and one bounded refresh of previously seen young pools."""
    sources = dict(SOURCES)
    if watch:
        sources["Watch"] = "pools/multi/" + ",".join(watch[:WATCH_LIMIT])

    def fetch(path):
        try:
            rows = read(f"{data.API}/networks/solana/{path}", timeout=5)["data"]
            if not isinstance(rows, list):
                raise ValueError
            return rows, clock(), None
        except (OSError, HTTPException, ValueError, KeyError, TypeError) as exc:
            return [], None, type(exc).__name__

    pools, errors = {}, []
    with ThreadPoolExecutor(max_workers=len(sources)) as workers:
        for source, (rows, now, error) in zip(sources, workers.map(fetch, sources.values())):
            if error:
                errors.append(f"{source}: {error}")
                continue
            valid = 0
            for row in rows:
                try:
                    p = parse_pool(row, now)
                except (KeyError, ValueError, TypeError, AttributeError, IndexError, ArithmeticError):
                    continue
                if p:
                    valid += 1
                    pools.setdefault(p["id"], dict(p, source=source))
            if rows and not valid:
                errors.append(f"{source}: no usable rows")
    return list(pools.values()), errors


def watch_next(pools):
    young = [p for p in pools if p["pump"] and p["age_minutes"] < 30]
    young.sort(key=lambda p: p["liquidity"] or 0, reverse=True)
    return [p["address"] for p in young[:WATCH_LIMIT]]


def recent(row, now, seconds):
    try:
        age = (now - datetime.fromisoformat(row["observed"])).total_seconds()
        return 0 <= age <= seconds
    except (TypeError, KeyError, ValueError):
        return False


def screen(p):
    if not p["pump"]:
        return "Other venue"
    if p["age_minutes"] < 10:
        return "Under 10 min"
    if not all(paper.numeric(p[k]) for k in ("price", "liquidity", "volume", "move", "v5", "b5", "s5")):
        return "Missing data"
    if p["price"] <= 0 or p["liquidity"] < paper.MIN_LIQUIDITY:
        return "Thin pool"
    if p["volume"] < paper.MIN_VOLUME or p["v5"] < 2500:
        return "Low volume"
    if p["s5"] < 3 or p["b5"] < 10:
        return "Thin trading"
    if not 2 <= p["move"] <= 25:
        return "Overextended" if p["move"] > 25 else "Weak move"
    if p["share"] < .60:
        return "Weak buying"
    if p["burst"] is None or p["burst"] < 2:
        return "No burst"
    return "Candidate"


def get_quotes(pools):
    def fetch(pool):
        return data.dex_quote(pool, timeout=5)
    if not pools:
        return {}
    with ThreadPoolExecutor(max_workers=CHECK_LIMIT + paper.MAX_POSITIONS) as workers:
        return dict(zip((p["id"] for p in pools), workers.map(fetch, pools)))


def cycle(state, pools, errors, *, armed=False, adaptive=False, quotes=get_quotes, clock=utc_now):
    """One scan of the supplied paper account. Trade each mint at most once per account."""
    start = clock()
    if state["last_scan"] and (start - datetime.fromisoformat(state["last_scan"])).total_seconds() < INTERVAL:
        return
    rows = [dict(p, reason=screen(p)) for p in pools]
    rows.sort(key=lambda p: (p["reason"] == "Candidate", p["pump"], p["burst"] or 0, p["v5"] or 0),
              reverse=True)
    held = list(state["positions"].values())
    traded = state.setdefault("traded", set())
    shortlist = {}
    for p in rows:
        if not recent(p, start, INTERVAL):
            p["reason"] = "Stale"
        elif p["id"] in state["positions"]:
            p["reason"] = "Holding"
        elif p["token"] in traded:
            p["reason"] = "Already tested"
        elif p["reason"] == "Candidate":
            if p["token"] in shortlist:
                p["reason"] = "Same mint"
            elif len(shortlist) >= CHECK_LIMIT:
                p["reason"] = "Not checked"
            else:
                shortlist[p["token"]] = p

    # A held pool still needs an independent exit check during a discovery outage.
    lab = learning.book(state) if adaptive or "horizon_lab" in state else None
    requested = {p["id"]: p for p in (*held, *shortlist.values())}
    if adaptive:
        for key, item in lab["pending"].items():
            requested.setdefault(key, item["pool"])
    results = quotes(list(requested.values()))
    now = clock()
    usable = {key: q for key, q in results.items() if q and recent(q, now, 20)
              and (q.get("sells_m5") or 0) >= 1}
    if adaptive:
        learning.refresh(lab, usable, now)
    passed, eligible = [], []
    for p in shortlist.values():
        q = usable.get(p["id"])
        if not recent(p, now, INTERVAL):
            p["reason"] = "Stale"
        elif not q:
            p["reason"] = "No fresh quote / sells"
        elif not paper.check(p, q) or not 0 < (q.get("move_m5") or 0) <= 25:
            p["reason"] = "DEX mismatch"
        else:
            p["reason"] = "Confirmed"
            passed.append(p)
            if adaptive:
                p["profile"], p["horizon_reason"] = learning.choose(lab, learning.cohort(p), now)
                learning.enroll(lab, p, q, now, already_traded=p["token"] in traded)
                if p["profile"] == "skip":
                    p["reason"] = "Skipped by paper learner"
                    continue
            eligible.append(p)

    before = len(state["history"])
    paper.step(state, eligible if armed else [], lambda p: usable.get(p["id"]), now,
               screen_pool=screen, min_interval=INTERVAL, exit_rule=learning.exit_rule)
    for p in eligible:
        if p["id"] in state["positions"]:
            p["reason"] = "Paper entry"
            traded.add(p["token"])
        elif armed:
            p["reason"] = "Account limit"
    for pos in state["positions"].values():
        q = usable.get(pos["id"])
        pos["marked"] = bool(q and (q.get("liquidity") or 0) >= 10000 and (q.get("sells") or 0) >= 1)
    for t in state["history"][before:]:
        if t["side"] == "SELL":
            for row in rows:
                if row["id"] == t["id"]:
                    row["reason"] = "Paper exit"
    activity = state.setdefault("activity", [])
    activity.insert(0, {"UTC": now.strftime("%H:%M:%S"), "Pools": len(rows), "Matched": len(passed),
                        "Paper trades": len(state["history"]) - before,
                        "Feed issues": ", ".join(errors) or "—"})
    del activity[30:]
    state.update(rows=rows, errors=errors, passed=len(passed), checked=len(shortlist), adaptive=adaptive)
