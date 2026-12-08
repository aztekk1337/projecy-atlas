import unittest
import json
from oracle_chart import chart_html,SYMBOLS

class ChartTests(unittest.TestCase):
    def test_all_assets_and_intervals(self):
        for asset,symbol in SYMBOLS.items():
            for interval in ("1","5","15","60","D"):
                html=chart_html(asset,interval)
                config=json.loads(html.split(" async>")[1].split("</script>")[0])
                self.assertEqual(config["symbol"],symbol)
                self.assertEqual(config["interval"],interval)
                self.assertEqual(config["theme"],"dark")
                self.assertIn("by TradingView",html)
                self.assertIn("embed-widget-advanced-chart.js",html)
    def test_reject_unknown_input(self):
        with self.assertRaises(KeyError):
            chart_html("bad","1")
        with self.assertRaises(ValueError):
            chart_html("BTC","bad")
