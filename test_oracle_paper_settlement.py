import shutil
import subprocess
import unittest
from datetime import timedelta
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from unittest.mock import patch

from oracle_paper_settlement import SettlementCache, official_result, valid_ticker
from oracle_jsonl import utc_now
from test_oracle_contract import market


class PaperSettlementTests(unittest.TestCase):
    def test_only_expected_market_tickers(self):
        self.assertEqual(valid_ticker("KXBTC15M-TEST"), "BTC")
        self.assertIsNone(valid_ticker("https://example.com"))
        self.assertIsNone(valid_ticker("KXBTC15M-" + "A"*100))

    def test_official_result_rejects_inconsistent_price(self):
        now = utc_now()
        info = market(now - timedelta(hours=1))
        row = {**info, "target": "50000", "result": "yes", "settlement_index": "50001",
               "settled_at": now, "source": "Kalshi finalized market REST"}
        with patch("oracle_paper_settlement.settlement", return_value=row):
            self.assertEqual(official_result(info["ticker"])["result"], "yes")
        with patch("oracle_paper_settlement.settlement", return_value={**row, "settlement_index": "49999"}):
            self.assertIsNone(official_result(info["ticker"]))

    def test_lookup_is_nonblocking_and_cached(self):
        ready = Event()
        def fetch(ticker):
            ready.wait(3)
            return {"ticker": ticker}
        cache = SettlementCache(fetch)
        ticker = "KXBTC15M-TEST"
        try:
            started = monotonic()
            self.assertEqual(cache.poll([ticker]), {})
            self.assertLess(monotonic()-started, .25)
            ready.set()
            until = monotonic()+1
            result = {}
            while monotonic()<until and not result:
                result=cache.poll([ticker])
                sleep(.005)
            self.assertEqual(result[ticker]["ticker"], ticker)
            self.assertEqual(cache.poll([ticker]), result)
        finally:
            ready.set()
            cache.pool.shutdown(wait=True)

    @unittest.skipUnless(shutil.which("node"), "Node required for browser simulation tests")
    def test_browser_paper_book(self):
        subprocess.run(["node", "--test", "test_oracle_paper_js.cjs"],
                       cwd=Path(__file__).parent, check=True, capture_output=True, text=True)
