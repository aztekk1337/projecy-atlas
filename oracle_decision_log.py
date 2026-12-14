"""Minute aggregates of the actual strict confirmation decisions; writes off its hot loop."""
from collections import Counter
from queue import Queue, Full
from oracle_sql_archive import SqlArchive, journal


class DecisionLog:
    def __init__(self, root):
        self.root = root
        self.journal = None if isinstance(root, SqlArchive) else journal(root, "confirmed-btc-decisions.jsonl")
        self.bucket = None
        self.counts = Counter()
        self.pending = Queue(maxsize=16)

    def sample(self, ticker, now, reason):
        key = (ticker or "NO_VERIFIED_CONTRACT", int(now.timestamp() // 60))
        if key != self.bucket:
            if self.bucket is not None:
                old_ticker, minute = self.bucket
                row = {"ticker": old_ticker, "minute": minute, "counts": dict(self.counts)}
                try:
                    self.pending.put_nowait(row)
                except Full:
                    print("Oracle decision log backlog full; minute dropped", flush=True)
            self.bucket, self.counts = key, Counter()
        self.counts[reason] += 1

    def run(self):
        while True:
            row = self.pending.get()
            try:
                key = f"{row['ticker']}:{row['minute']}"
                if isinstance(self.root, SqlArchive):
                    self.root.record_decision(key, row)
                else:
                    self.journal.put(key, row)
            except (OSError, ValueError):
                print("Oracle decision log write failed; minute unavailable", flush=True)
