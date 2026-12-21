from datetime import datetime, timezone
from unittest import TestCase

from oracle_contract_data import official_terms
from oracle_quant_adapter import live_forecast
from oracle_reference_continuity import reference_tail
from test_oracle_contract import market


class ContinuityTests(TestCase):
    def now(self, offset):
        return datetime.fromtimestamp(1796731800 + offset, timezone.utc)

    def tick(self, offset):
        t = self.now(offset).timestamp()
        return {"source_ms": int(t * 1000), "received": t + .10,
                "price": 50000 + offset % 3, "window": None}

    def test_brief_reconnect_recovers_without_rebuilding_all_30_ticks(self):
        cache = {}
        known = [self.tick(i) for i in range(30)]
        self.assertEqual(reference_tail(cache, "BRTI", known, self.now(30)), known)
        self.assertEqual(reference_tail(cache, "BRTI", [], self.now(31)), [])
        self.assertEqual(reference_tail(cache, "BRTI", known[-1:], self.now(34)), [])
        new = self.tick(32)
        now = self.now(33)
        recovered = reference_tail(cache, "BRTI", [new], now)
        self.assertEqual(recovered, known + [new])
        self.assertEqual(reference_tail(cache, "ETHUSD", [new], now), [new])
        terms = official_terms("BTC", market(now))
        self.assertIsNotNone(live_forecast(terms, recovered, now, simulate=False).get("probability_yes"))

    def test_long_gap_still_withholds_forecast(self):
        cache = {}
        reference_tail(cache, "BRTI", [self.tick(i) for i in range(30)], self.now(30))
        now = self.now(39)
        recovered = reference_tail(cache, "BRTI", [self.tick(38)], now)
        result = live_forecast(official_terms("BTC", market(now)), recovered, now, simulate=False)
        self.assertIn("Reference sequence has a gap", result["reason"])
        self.assertEqual(result["warmup_ticks"], 1)
