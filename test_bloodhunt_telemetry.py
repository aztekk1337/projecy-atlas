import unittest
from datetime import datetime,timezone,timedelta
from test_bloodhunt import p,q,NOW
from bloodhunt_engine import fresh
from bloodhunt_telemetry import run_scan,position_rows,scan_summary

class TelemetryTests(unittest.TestCase):
    def test_rejection_counts(self):
        out=scan_summary([p(),p("solana:b",liquidity=1),p("solana:c",liquidity=1)])
        self.assertEqual(out,{"discovered":3,"qualified":1,"rejections":{"Low liquidity":2}})
    def test_research_does_not_trade(self):
        s=fresh(); r=run_scan(s,[p()],[],lambda _:q(),auto=False,now=NOW)
        self.assertEqual(r["status"],"RESEARCH")
        self.assertEqual(s["cash"],50)
        self.assertEqual(r["new_trades"],0)
        self.assertEqual(s["scan_count"],1)
    def test_feed_failure_is_recorded(self):
        s=fresh();r=run_scan(s,[],["HTTPError"],lambda _:None,now=NOW)
        self.assertEqual(r["status"],"FEED ERROR")
        self.assertIsNone(s["last_scan"])
        self.assertEqual(s["cash"],50)
        self.assertEqual(s["telemetry"]["errors"],["HTTPError"])
    def test_real_events_and_pnl(self):
        s=fresh();r=run_scan(s,[p()],[],lambda _:q(),now=NOW)
        self.assertEqual(r["status"],"BOUGHT")
        self.assertEqual(r["new_trades"],1)
        self.assertLess(position_rows(s)[0]["Est. P&L ($)"],0)
        r=run_scan(s,[],[],lambda _:q(price=1.5),now=NOW+timedelta(minutes=3))
        self.assertEqual(r["status"],"SOLD")
        self.assertEqual(r["new_trades"],1)
        self.assertFalse(position_rows(s))
    def test_no_fake_trades(self):
        s=fresh();r=run_scan(s,[p(liquidity=1)],[],lambda _:q(),now=NOW)
        self.assertEqual(r["status"],"NO TRADE")
        self.assertEqual(r["new_trades"],0)
        self.assertEqual(s["history"],[])
if __name__=="__main__":
    unittest.main()
