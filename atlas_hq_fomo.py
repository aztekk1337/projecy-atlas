"""Native Atlas HQ FOMO discovery. No account, execution, or persistence."""
from threading import Lock
from time import monotonic
from urllib.parse import parse_qs

from atlas_fomo import discover, recent, screen, utc_now, watch_next

REFRESH_SECONDS = 60
ERROR_RETRY_SECONDS = 30
MAX_AGE_SECONDS = 90
MAX_ROWS = 40
MODES = {"all", "pump", "candidate"}
FIELDS = (
    "id", "network", "address", "token", "name", "source", "observed", "age_minutes",
    "price", "liquidity", "volume", "move", "v5", "b5", "s5", "share", "burst", "pump",
)


class FomoRoutes:
    def __init__(self, scan=discover, *, clock=monotonic, now=utc_now):
        self.scan, self.clock, self.now = scan, clock, now
        self.lock = Lock()
        self.expiry, self.cache, self.watch = float("-inf"), None, ()

    def route(self, query):
        bad = 400, {"error": "Invalid FOMO request."}
        if len(query) > 60:
            return bad
        try:
            args = parse_qs(query, strict_parsing=True, keep_blank_values=True, max_num_fields=1)
        except ValueError:
            return bad
        mode = args.get("filter", ["all"])[0]
        if set(args) - {"filter"} or mode not in MODES:
            return bad
        if not self.lock.acquire(blocking=False):
            return 503, {"status": "refreshing", "error": "FOMO Radar is refreshing.", "pools": []}
        try:
            if self.cache is None or self.clock() >= self.expiry:
                try:
                    pools, errors = self.scan(self.watch)
                    completed = self.now()
                    pools = [p for p in pools if recent(p, completed, MAX_AGE_SECONDS)]
                    if pools:
                        self.watch = tuple(watch_next(pools))
                    rows = [{**{key: p.get(key) for key in FIELDS}, "reason": screen(p)} for p in pools]
                    rows.sort(key=lambda p: (p["reason"] == "Candidate", p["pump"],
                                             p["burst"] or 0, p["v5"] or 0), reverse=True)
                    # Report known source IDs only, not upstream exception messages.
                    issues = sorted({e.split(":", 1)[0] for e in errors}
                                    & {"New", "Trending", "PumpSwap", "Watch"})
                    status = "partial" if issues and rows else "unavailable" if issues else "ready"
                except Exception:
                    completed, rows, issues, status = self.now(), [], [], "unavailable"
                self.cache = completed, rows, issues, status
                self.expiry = self.clock() + (ERROR_RETRY_SECONDS if status == "unavailable" else REFRESH_SECONDS)
            completed, rows, issues, status = self.cache
            now = self.now()
            current = [p for p in rows if recent(p, now, MAX_AGE_SECONDS)]
            if rows and not current:
                status = "unavailable"
            counts = {"all": len(current), "pump": sum(bool(p["pump"]) for p in current),
                      "candidate": sum(p["reason"] == "Candidate" for p in current)}
            if mode == "pump":
                current = [p for p in current if p["pump"]]
            elif mode == "candidate":
                current = [p for p in current if p["reason"] == "Candidate"]
            response = {"status": status, "as_of": completed.isoformat(), "filter": mode,
                        "counts": counts, "source_issues": issues[:], "pools": [p.copy() for p in current[:MAX_ROWS]],
                        "refresh_seconds": REFRESH_SECONDS}
            if status == "unavailable":
                response["error"] = "FOMO discovery is unavailable. No current results."
            return (503 if status == "unavailable" else 200), response
        finally:
            self.lock.release()
