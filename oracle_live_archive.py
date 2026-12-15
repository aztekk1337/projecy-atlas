"""Nonblocking, bounded SQL read cache for the one-second chart fragment."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
import time


class LiveArchiveCache:
    def __init__(self, refresh=90, max_age=100, retry=30, capacity=12):
        self.refresh, self.max_age, self.retry, self.capacity = refresh, max_age, retry, capacity
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="atlas-live-archive")
        self.lock = Lock()
        self.state = OrderedDict()

    @staticmethod
    def fetch(root, ticker, version):
        data = root.live_view(ticker, version)
        return time.monotonic(), data

    def poll(self, root, ticker, version):
        key = (root, ticker, version)
        now = time.monotonic()
        with self.lock:
            item = self.state.get(key)
            if item is None:
                # Do not queue unlimited tasks if database connections are slow.
                if len(self.state) >= self.capacity:
                    removable = next((k for k, v in self.state.items() if v["future"] is None or v["future"].done()), None)
                    if removable is None:
                        return "loading", None
                    self.state.pop(removable)
                item = {"future": None, "data": None, "at": 0., "next": 0., "failed": False}
                self.state[key] = item
            self.state.move_to_end(key)
            future = item["future"]
            if future is not None and future.done():
                item["future"] = None
                try:
                    item["at"], item["data"] = future.result()
                    item["next"] = item["at"] + self.refresh
                    item["failed"] = False
                except Exception:
                    item["data"] = None
                    item["failed"] = True
                    item["next"] = now + self.retry
            if item["future"] is None and now >= item["next"]:
                running = sum(v["future"] is not None and not v["future"].done() for v in self.state.values())
                if running < 2:
                    item["future"] = self.pool.submit(self.fetch, root, ticker, version)
            if item["data"] is not None and now - item["at"] <= self.max_age:
                return "ready", item["data"]
            return ("unavailable" if item["failed"] else "loading"), None


CACHE = LiveArchiveCache()


def live_archive(root, ticker, version):
    return CACHE.poll(root, ticker, version)
