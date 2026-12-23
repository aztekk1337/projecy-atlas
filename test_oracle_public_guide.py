import math
import unittest

from oracle_public_guide import distance_guide, minute_sigma, normal_cdf


class PublicGuideTests(unittest.TestCase):
    def test_distance_above_the_reference_leans_yes(self):
        guide = distance_guide(101, 100, 0.0004, 8)
        self.assertGreater(guide["probability_yes"], 0.55)
        self.assertAlmostEqual(guide["gap"], 1)

    def test_distance_below_the_reference_leans_no(self):
        guide = distance_guide(99, 100, 0.0004, 8)
        self.assertLess(guide["probability_yes"], 0.45)

    def test_even_price_stays_near_the_middle(self):
        guide = distance_guide(100, 100, 0.001, 10)
        self.assertAlmostEqual(guide["probability_yes"], 0.5, places=2)

    def test_refuses_a_closed_or_empty_input(self):
        self.assertIsNone(distance_guide(100, 100, 0.001, 0))
        self.assertIsNone(distance_guide(None, 100, 0.001, 5))
        self.assertIsNone(minute_sigma([100, 101]))

    def test_sigma_uses_completed_returns(self):
        closes = [100 * math.exp(0.001 * i) for i in range(12)]
        self.assertGreater(minute_sigma(closes), 0)
        self.assertAlmostEqual(normal_cdf(0), 0.5, places=2)


if __name__ == "__main__":
    unittest.main()
