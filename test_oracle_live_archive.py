from threading import Event
from time import monotonic, sleep
from unittest import TestCase
from oracle_live_archive import LiveArchiveCache


class FakeRoot:
    def __init__(self):
        self.release = Event()
        self.entered = Event()
        self.calls = 0
        self.fail = False

    def live_view(self, ticker, version):
        self.calls += 1
        self.entered.set()
        self.release.wait(3)
        if self.fail:
            raise OSError("test failure")
        return {"ticker": ticker, "version": version}


class LiveArchiveTest(TestCase):
    def test_slow_database_does_not_block_and_reads_are_deduplicated(self):
        cache = LiveArchiveCache(refresh=10)
        root = FakeRoot()
        try:
            at = monotonic()
            self.assertEqual(cache.poll(root, "A", "v"), ("loading", None))
            self.assertLess(monotonic() - at, .25)
            self.assertTrue(root.entered.wait(1))
            for _ in range(20):
                self.assertEqual(cache.poll(root, "A", "v"), ("loading", None))
            self.assertEqual(root.calls, 1)
            root.release.set()
            deadline = monotonic() + 1
            while monotonic() < deadline:
                status, data = cache.poll(root, "A", "v")
                if status == "ready":
                    break
                sleep(.005)
            self.assertEqual(data, {"ticker": "A", "version": "v"})
            self.assertEqual(cache.poll(root, "B", "v"), ("loading", None))
        finally:
            root.release.set()
            cache.pool.shutdown(wait=True)

    def test_failure_is_not_retried_every_tick(self):
        cache = LiveArchiveCache(retry=30)
        root = FakeRoot()
        root.fail = True
        root.release.set()
        try:
            cache.poll(root, "A", "v")
            deadline = monotonic() + 1
            while monotonic() < deadline:
                if cache.poll(root, "A", "v")[0] == "unavailable":
                    break
                sleep(.005)
            for _ in range(20):
                self.assertEqual(cache.poll(root, "A", "v"), ("unavailable", None))
            self.assertEqual(root.calls, 1)
        finally:
            cache.pool.shutdown(wait=True)
