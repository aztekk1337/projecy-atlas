from datetime import datetime, timedelta, timezone
from unittest import TestCase

from oracle_advisor import OracleAdvisor, chop_box


OPEN = datetime(2026, 12, 23, 14, 0, tzinfo=timezone.utc)
TICKER = "KXBTC15M-FIXTURE"


def book(yes_bid=.48, yes_ask=.50, no_bid=.50, no_ask=.52, volume=120):
    row = {"yes_bid": yes_bid, "yes_ask": yes_ask, "no_bid": no_bid, "no_ask": no_ask}
    if volume is not None:
        row["volume"] = volume
    return row


def seed_chop(advisor, close=50000.0):
    for i, ticker in enumerate(("C1", "C2", "C3")):
        opened = OPEN - timedelta(minutes=45 - 15 * i)
        advisor.update(ticker, opened, close + i * 10, .70, opened + timedelta(minutes=5),
                       book=book(), ev_yes=.12, ev_no=-.2)
        advisor.end_cycle()


class OracleAdvisorTests(TestCase):
    def setUp(self):
        self.advisor = OracleAdvisor()

    def tick(self, price, probability, now=None, quotes=None, **kwargs):
        now = now or (OPEN + timedelta(minutes=4))
        return self.advisor.update(TICKER, OPEN, price, probability, now,
                                   book=quotes if quotes is not None else book(), **kwargs)

    def moved(self, probability=.70, **kwargs):
        self.tick(50000.0, probability, now=OPEN + timedelta(seconds=20), **kwargs)
        return self.tick(50040.0, probability, now=OPEN + timedelta(minutes=4), **kwargs)

    def test_chop_box_forces_sit_out(self):
        self.assertTrue(chop_box([50000.0, 50020.0, 50010.0]))
        self.assertFalse(chop_box([50000.0, 50100.0, 50200.0]))
        seed_chop(self.advisor)
        reading = self.moved(.78, ev_yes=.18, ev_no=-.25)
        self.assertTrue(reading["sit_out_flags"]["chop_box"])
        self.assertEqual(reading["locked_call"], "SIT_OUT")
        self.assertEqual(reading["action"], "SIT_OUT")
        self.assertIn("Chop box across last 3 closes", reading["reasons"])

    def test_flat_open_blocks_lock_and_entry(self):
        reading = self.tick(50000.0, .72, ev_yes=.16, ev_no=-.22)
        self.assertTrue(reading["sit_out_flags"]["flat_open"])
        self.assertLess(abs(reading["open_move_pct"]), .03)
        self.assertEqual(reading["locked_call"], "SIT_OUT")
        self.assertIn(reading["action"], ("WAIT", "SIT_OUT"))
        self.assertIn("Flat open (<0.03% move)", reading["reasons"])
        later = self.tick(50010.0, .72, ev_yes=.16, ev_no=-.22)
        self.assertTrue(later["sit_out_flags"]["flat_open"])
        self.assertNotEqual(later["action"], "ENTER_YES")

    def test_thin_session_raises_lock_and_ev_gates(self):
        thin = datetime(2026, 12, 23, 21, 30, tzinfo=timezone.utc)
        opened = thin.replace(minute=30, second=0, microsecond=0)
        self.advisor.update(TICKER, opened, 50000.0, .60, opened + timedelta(seconds=15),
                            book=book(), ev_yes=.03, ev_no=-.1)
        weak = self.advisor.update(TICKER, opened, 50040.0, .60, opened + timedelta(minutes=4),
                                   book=book(), ev_yes=.03, ev_no=-.1)
        self.assertTrue(weak["sit_out_flags"]["thin_session"])
        self.assertEqual(weak["session_utc_hour"], 21)
        self.assertEqual(weak["locked_call"], "SIT_OUT")
        self.assertNotEqual(weak["action"], "ENTER_YES")
        self.assertIn("Thin UTC session (21–23 UTC)", weak["reasons"])
        locked = self.advisor.update(TICKER, opened, 50050.0, .66, opened + timedelta(minutes=5),
                                     book=book(), ev_yes=.015, ev_no=-.1)
        self.assertEqual(locked["locked_call"], "YES")
        self.assertEqual(locked["action"], "WAIT")
        entered = self.advisor.update(TICKER, opened, 50055.0, .66, opened + timedelta(minutes=6),
                                      book=book(), ev_yes=.03, ev_no=-.1)
        self.assertEqual(entered["action"], "ENTER_YES")

    def test_wide_spread_blocks_entry(self):
        wide = book(yes_bid=.46, yes_ask=.55, no_bid=.45, no_ask=.54, volume=120)
        reading = self.moved(.74, quotes=wide, ev_yes=.14, ev_no=-.2)
        self.assertGreaterEqual(reading["market_flow"]["spread_cents"], 8.0)
        self.assertTrue(reading["sit_out_flags"]["wide_spread"])
        self.assertEqual(reading["locked_call"], "YES")
        self.assertEqual(reading["action"], "WAIT")
        self.assertTrue(any(reason.startswith("Wide Kalshi spread") for reason in reading["reasons"]))

    def test_low_volume_blocks_entry(self):
        reading = self.moved(.74, quotes=book(volume=24), ev_yes=.14, ev_no=-.2)
        self.assertEqual(reading["market_flow"]["volume"], 24)
        self.assertTrue(reading["sit_out_flags"]["low_volume"])
        self.assertEqual(reading["locked_call"], "YES")
        self.assertEqual(reading["action"], "WAIT")
        self.assertIn("Low Kalshi volume (24 contracts)", reading["reasons"])

    def test_smart_money_early_yes_and_no_drift(self):
        first = self.tick(50000.0, .55, now=OPEN + timedelta(seconds=10),
                          quotes=book(yes_bid=.49, yes_ask=.51))
        self.assertEqual(first["market_flow"]["yes_open_mid"], .50)
        yes = self.tick(50040.0, .62, now=OPEN + timedelta(minutes=2),
                        quotes=book(yes_bid=.535, yes_ask=.555), ev_yes=.08, ev_no=-.12)
        self.assertGreaterEqual(yes["market_flow"]["yes_drift_cents"], 4.0)
        self.assertEqual(yes["market_flow"]["smart_money"], "YES")
        self.assertTrue(any("Smart-money YES drift" in reason for reason in yes["reasons"]))

        other = OracleAdvisor()
        other.update(TICKER, OPEN, 50000.0, .45, OPEN + timedelta(seconds=10),
                     book=book(yes_bid=.49, yes_ask=.51))
        no = other.update(TICKER, OPEN, 49960.0, .38, OPEN + timedelta(minutes=2),
                          book=book(yes_bid=.445, yes_ask=.465), ev_yes=-.12, ev_no=.08)
        self.assertLessEqual(no["market_flow"]["yes_drift_cents"], -4.0)
        self.assertEqual(no["market_flow"]["smart_money"], "NO")

        late = other.update(TICKER, OPEN, 49940.0, .38, OPEN + timedelta(minutes=8),
                            book=book(yes_bid=.40, yes_ask=.42), ev_yes=-.12, ev_no=.08)
        self.assertEqual(late["market_flow"]["smart_money"], "NO")

    def test_locked_call_persists_across_ticks(self):
        first = self.moved(.62, ev_yes=.09, ev_no=-.14)
        self.assertEqual(first["locked_call"], "YES")
        locked_at = first["locked_at_ms"]
        later = self.tick(50080.0, .51, now=OPEN + timedelta(minutes=8), ev_yes=.01, ev_no=-.05)
        self.assertEqual(later["locked_call"], "YES")
        self.assertEqual(later["locked_at_ms"], locked_at)

        fade = OracleAdvisor()
        fade.update(TICKER, OPEN, 50000.0, .38, OPEN + timedelta(seconds=20), book=book())
        locked_no = fade.update(TICKER, OPEN, 49950.0, .38, OPEN + timedelta(minutes=4),
                                book=book(), ev_yes=-.14, ev_no=.09)
        self.assertEqual(locked_no["locked_call"], "NO")
        held = fade.update(TICKER, OPEN, 49920.0, .49, OPEN + timedelta(minutes=9),
                           book=book(), ev_yes=-.04, ev_no=.01)
        self.assertEqual(held["locked_call"], "NO")
        self.assertEqual(held["locked_at_ms"], locked_no["locked_at_ms"])

    def test_opposing_early_warning_downgrades_action(self):
        locked = self.moved(.71, ev_yes=.15, ev_no=-.2)
        self.assertEqual(locked["action"], "ENTER_YES")
        warned = self.tick(50060.0, .68, now=OPEN + timedelta(minutes=6), ev_yes=.14, ev_no=-.18,
                           early_warning=True,
                           pre_reversal={"early_warning": True, "target_side": "NO", "score": .81})
        self.assertEqual(warned["locked_call"], "YES")
        self.assertIn(warned["action"], ("WAIT", "SIT_OUT"))
        self.assertIn("Pre-reversal warning opposes YES", warned["reasons"])

    def test_clean_enter_yes_and_enter_no(self):
        yes = self.moved(.72, ev_yes=.16, ev_no=-.22)
        self.assertEqual(yes["locked_call"], "YES")
        self.assertEqual(yes["action"], "ENTER_YES")
        self.assertFalse(any(yes["sit_out_flags"].values()))
        self.assertGreaterEqual(len(yes["reasons"]), 1)
        self.assertLessEqual(len(yes["reasons"]), 4)
        for key in ("locked_call", "locked_at_ms", "action", "reasons", "sit_out_flags",
                    "market_flow", "session_utc_hour", "open_move_pct"):
            self.assertIn(key, yes)

        no_advisor = OracleAdvisor()
        no_advisor.update(TICKER, OPEN, 50000.0, .28, OPEN + timedelta(seconds=20),
                          book=book(), ev_yes=-.22, ev_no=.16)
        no = no_advisor.update(TICKER, OPEN, 49950.0, .28, OPEN + timedelta(minutes=4),
                               book=book(), ev_yes=-.22, ev_no=.16)
        self.assertEqual(no["locked_call"], "NO")
        self.assertEqual(no["action"], "ENTER_NO")
