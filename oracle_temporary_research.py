"""Bounded in-process recording and delivery for dashboards without a volume."""

from collections import OrderedDict
from threading import RLock, Thread
import time
from urllib.error import HTTPError

from discord_delivery import Outbox, post
from oracle_contract_data import settlement
from oracle_contract_service import verified_settlement
from oracle_jsonl import utc, utc_now


class MemoryJournal:
    def __init__(self, _path):
        self.lock = RLock()
        self.entries = OrderedDict()

    @property
    def keys(self):
        return list(self.entries)

    def open(self):
        return self.lock

    def append(self, stream, key, row):
        self.entries[key] = row

    def put(self, key, row):
        with self.lock:
            if key in self.entries:
                return False
            self.append(None, key, row)
            return True


class TemporaryResearch:
    def __init__(self, url=None, fetch=settlement, sender=post, start=True):
        from pathlib import Path

        self.entries = OrderedDict()
        self.outcomes = {}
        self.retry_at = {}
        self.lock = RLock()
        self.fetch = fetch
        self.outbox = Outbox(Path("."), url, sender=sender, journal=MemoryJournal) if url else None
        if start:
            Thread(target=self.run, name="atlas-temporary-research", daemon=True).start()

    def record(self, row):
        with self.lock:
            if row["id"] in self.entries or utc_now() >= utc(row["close"]):
                return False
            if len(self.entries) >= 1024:
                # Expiration is explicit in the UI. Avoid unbounded RAM and broadcast state.
                return False
            self.entries[row["id"]] = row
            return True

    def history(self, asset):
        with self.lock:
            rows = [row.copy() for row in self.entries.values() if row["asset"] == asset]
            outcomes = {row["ticker"]: self.outcomes[row["ticker"]].copy() for row in rows
                        if row["ticker"] in self.outcomes}
            return rows, outcomes

    def counts(self, asset):
        with self.lock:
            rows = [row for row in self.entries.values() if row["asset"] == asset]
            return len(rows), sum(row["ticker"] in self.outcomes for row in rows)

    def cycle(self, now):
        from atlas_discord import research_event

        with self.lock:
            rows = list(self.entries.values())
            pending = {}
            for row in rows:
                ticker = row["ticker"]
                if (ticker not in self.outcomes and now >= utc(row["close"])
                        and time.monotonic() >= self.retry_at.get(ticker, 0)):
                    pending[ticker] = row
        for ticker, row in list(pending.items())[:4]:
            self.retry_at[ticker] = time.monotonic() + 60
            try:
                outcome = verified_settlement(row, self.fetch(ticker), now)
            except HTTPError as error:
                if error.code == 429:
                    # Back off all temporary settlement requests together.
                    from market_streams import retry_after
                    return retry_after(error.headers.get("Retry-After") if error.headers else None)
                continue
            except (OSError, ValueError, TypeError):
                continue
            if outcome:
                with self.lock:
                    self.outcomes[ticker] = outcome
        if self.outbox:
            for row in rows:
                self.outbox.queue(*research_event(row, volatile=True))
                outcome = self.outcomes.get(row["ticker"])
                if outcome:
                    self.outbox.queue(*research_event(row, outcome, volatile=True))
            self.outbox.flush()
        return 15

    def run(self):
        while True:
            try:
                delay = self.cycle(utc_now())
            except (OSError, ValueError, TypeError):
                delay = 15
            time.sleep(max(5, delay))
