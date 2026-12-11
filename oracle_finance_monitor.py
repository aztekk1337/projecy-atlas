"""Bounded, optional finance discovery loop for the existing private collector."""

import json
from pathlib import Path
from threading import Event
from uuid import uuid4

from oracle_finance import FinanceFeed, SERIES_ID
from oracle_jsonl import utc_now

MAX_SERIES = 4


def configured_series(value):
    tickers = [item.strip().upper() for item in (value or "").split(",") if item.strip()]
    if any(not SERIES_ID.fullmatch(ticker) for ticker in tickers):
        raise ValueError("Invalid finance monitor series identifier")
    unique = tuple(dict.fromkeys(tickers))
    if len(unique) > MAX_SERIES:
        raise ValueError(f"Finance monitor supports at most {MAX_SERIES} series")
    return unique


class FinanceMonitor:
    def __init__(self, root, tickers, feed=None):
        self.path = Path(root) / "finance-monitor.json"
        self.tickers = tickers
        self.feed = feed or FinanceFeed()
        self.known = {}
        self.refresh_after = 0.
        self.stop = Event()

    def cycle(self, now):
        catalog_error = ""
        if now.timestamp() >= self.refresh_after:
            catalog, catalog_error = self.feed.catalog()
            if not catalog_error:
                self.known = {item.ticker: item for item in catalog if item.ticker in self.tickers}
                self.refresh_after = now.timestamp() + 1800
        report = {}
        for ticker in self.tickers:
            series = self.known.get(ticker)
            rows, error = self.feed.snapshot(series) if series is not None else ([], catalog_error)
            status = error or ("Awaiting verified catalog" if series is None else "Available" if rows else "No active contract")
            report[ticker] = {"at": now.isoformat(), "status": status, "active": len(rows)}
        part = self.path.with_name(f".finance-monitor-{uuid4().hex}.tmp")
        try:
            with part.open("x", encoding="utf-8") as stream:
                json.dump(report, stream, allow_nan=False)
            part.replace(self.path)
        finally:
            part.unlink(missing_ok=True)
        return report

    def run(self):
        while not self.stop.is_set():
            self.cycle(utc_now())
            self.stop.wait(60)


def start_finance_monitor(root, get):
    if (not root or str(get("ATLAS_KALSHI_AUTHORIZED", "")).strip().lower() != "true"
            or str(get("ATLAS_FINANCE_MONITOR", "")).strip().lower() != "true"):
        return None
    tickers = configured_series(get("ATLAS_FINANCE_MONITOR_SERIES", ""))
    if not tickers:
        return None
    from atlas_worker import supervise_worker

    Path(root).mkdir(mode=0o700, exist_ok=True, parents=True)
    worker = FinanceMonitor(root, tickers)
    supervise_worker("atlas-finance-monitor", worker.run, worker.stop)
    return worker
