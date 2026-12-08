import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch
from live_data import parse_markets, probability, kalshi_markets

class LiveTests(unittest.TestCase):
    def test_active_markets_and_missing_quotes(self):
        now=datetime(2026,1,1,12,tzinfo=timezone.utc)
        base={"ticker":"KXBTC15M-TEST","status":"active","open_time":(now-timedelta(minutes=1)).isoformat(),"close_time":(now+timedelta(minutes=14)).isoformat(),"yes_bid_dollars":"0.40","yes_ask_dollars":"0.60"}
        rows=parse_markets({"markets":[base,{**base,"ticker":"KXETH15M-TEST"},{**base,"close_time":now.isoformat()},{**base,"status":"closed"}]},"BTC",now)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["mid"],.5)
        enriched={**base,"last_price_dollars":"0.55","volume_fp":"12.50","open_interest_fp":"8","floor_strike":100}
        row=parse_markets({"markets":[enriched]},"BTC",now)[0]
        self.assertEqual(row["last"],.55)
        self.assertEqual(row["volume"],12.5)
        self.assertEqual(row["floor_strike"],100)
        self.assertIsNone(rows[0]["last"])
        for bid,ask in [("0","1"),("0.8","0.2"),(None,"0.6")]:
            self.assertIsNone(parse_markets({"markets":[{**base,"yes_bid_dollars":bid,"yes_ask_dollars":ask}]},"BTC",now)[0]["mid"])
    def test_bad_values_and_offline(self):
        for x in (None,"bad","NaN","1.01","-1"):
            self.assertIsNone(probability(x))
        with patch("live_data.urlopen",side_effect=OSError):
            rows,err=kalshi_markets("BTC")
            self.assertEqual(rows,[])
            self.assertIn("unavailable",err)

    def test_authorization_fails_closed(self):
        import os
        from live_ui import server_opt_in
        for key in ("ATLAS_KALSHI_AUTHORIZED", "ATLAS_COINBASE_AUTHORIZED"):
            with self.subTest(key=key):
                with patch.dict(os.environ, {key: "false"}):
                    self.assertFalse(server_opt_in(key))
                with patch.dict(os.environ, {key: "true"}):
                    self.assertTrue(server_opt_in(key))
