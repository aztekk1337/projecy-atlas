import unittest
from atlas_seasons import THEMES,resolve_month,overlay

class SeasonalTests(unittest.TestCase):
    def test_all_months(self):
        self.assertEqual(set(THEMES),set(range(1,13)))
        for month in THEMES:
            self.assertEqual(resolve_month(month),month)
            html=overlay(month)
            self.assertEqual(html.count("<span style="),22)
            self.assertIn("pointer-events:none",html)
            self.assertIn("prefers-reduced-motion",html)
            self.assertIn("aria-hidden",html)
    def test_month_validation(self):
        for value in (None,True,"12",0,13,12.5,{}):
            self.assertEqual(resolve_month(value,11),11)
    def test_holidays(self):
        self.assertIn("❄",overlay(12))
        self.assertIn("🍁",overlay(11))
        self.assertIn("🦇",overlay(10))
if __name__=="__main__":
    unittest.main()
