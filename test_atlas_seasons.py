import unittest
from atlas_seasons import THEMES,BRANDING,resolve_month,overlay,branding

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
        self.assertIn("--size:22px",overlay(12))
        self.assertIn("opacity:.78",overlay(12))
        self.assertIn("🍁",overlay(11))
        self.assertIn("🦇",overlay(10))
    def test_branding_all_months(self):
        self.assertEqual(set(BRANDING),set(THEMES))
        for month in THEMES:
            css=branding(month)
            self.assertIn(BRANDING[month][0],css)
            self.assertIn(".atlas-hero",css)
            self.assertIn(".atlas-orbit::after",css)
            self.assertIn(".aztekk-watermark::after",css)
            self.assertIn(BRANDING[month][2],css)
    def test_winter_and_halloween_branding(self):
        self.assertIn("CRIMSON WINTER EDITION",branding(12))
        self.assertIn("HARVEST MOON EDITION",branding(11))
        self.assertIn("VAMPIRE HALLOWEEN",branding(10))
if __name__=="__main__":
    unittest.main()
