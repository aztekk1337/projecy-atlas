"""Build bounded time annotations for the official index chart."""

EVENTS = (
    ("absorption", "Possible absorption", "#f3b863"),
    ("exhaustion", "Possible exhaustion", "#eaa9c2"),
    ("divergence", "Flow divergence", "#c9a1ff"),
    ("volume_spike", "Volume spike", "#f7cf7e"),
)


def update_markers(history, snapshot, now):
    if not snapshot or not 0 <= now - snapshot["source"] <= 3:
        return {"events": (history or {}).get("events", []), "previous": [], "source": (history or {}).get("source")}
    history = history or {}
    events = [item for item in history.get("events", []) if now - item["time"] <= 360]
    time = int(snapshot["source"])
    flags = {name for name, _, _ in EVENTS if snapshot.get(name)}
    if (snapshot.get("relative_5s") or 0) >= 3:
        flags.add("volume_spike")
    previous = set(history.get("previous", []))
    if snapshot["source"] != history.get("source"):
        for name, label, color in EVENTS:
            if name in flags - previous:
                events.append({"time": time, "position": "aboveBar", "shape": "circle",
                               "color": color, "text": label})
    for trade in snapshot.get("large", []):
        identity = "kalshi-print:" + trade["id"]
        if not any(item.get("id") == identity for item in events) and trade["source"] <= trade["receipt"] <= now:
            yes = trade["side"] > 0
            events.append({"id": identity, "time": int(trade["source"]),
                           "position": "belowBar" if yes else "aboveBar",
                           "shape": "arrowUp" if yes else "arrowDown",
                           "color": "#86e5bf" if yes else "#ff7c9e",
                           "text": "Large Kalshi YES print" if yes else "Large Kalshi NO print"})
    return {"events": sorted(events, key=lambda item: item["time"])[-40:],
            "previous": sorted(flags), "source": snapshot["source"]}


def markers_for_bars(marker_state, bars):
    """Only overlay exact timestamps that have independently observed index bars."""
    return [{key: value for key, value in item.items() if key != "id"}
            for item in marker_state["events"] if item["time"] in bars]
