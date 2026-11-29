"""Numerical checks against a reference implementation and hand calculations."""

import math
import unittest

from scipy.stats import ttest_1samp

from researchguard.statistics import holm_adjust, paired_t


class StatisticsTests(unittest.TestCase):
    def test_holm_restores_order_and_preserves_monotonicity(self):
        actual = holm_adjust([0.06, 0.02, 0.025, 0.01])
        expected = [0.06, 0.06, 0.06, 0.04]
        for result, target in zip(actual, expected):
            self.assertAlmostEqual(result, target)

    def test_holm_handles_ties_and_blocked_slots(self):
        self.assertEqual(holm_adjust([0.02, 1, 0.02]), [0.06, 1.0, 0.06])

    def test_holm_rejects_invalid_p_values(self):
        for value in (math.nan, -0.01, 1.01):
            with self.subTest(value=value), self.assertRaises(ValueError):
                holm_adjust([value])

    def test_paired_test_and_interval_match_scipy(self):
        values = [0.8, 0.5, 0.9, 0.2, 0.6, 0.7, 0.5]
        result = paired_t(values, margin=0.3, alpha=0.05)
        reference = ttest_1samp(values, 0.3, alternative="greater")
        interval = ttest_1samp(values, 0).confidence_interval()
        self.assertAlmostEqual(result["raw_p"], reference.pvalue)
        self.assertAlmostEqual(result["pointwise_ci"][0], interval.low)
        self.assertAlmostEqual(result["pointwise_ci"][1], interval.high)

    def test_paired_test_blocks_degenerate_inputs(self):
        for values in ([1.0, 2.0], [1.0, 1.0, 1.0], [0, math.inf, 2]):
            with self.subTest(values=values), self.assertRaises(ValueError):
                paired_t(values, margin=0, alpha=0.05)


if __name__ == "__main__":
    unittest.main()
