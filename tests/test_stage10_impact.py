import unittest
from ai.impact_metrics import percentage_change, descriptive_status


class Stage10ImpactTests(unittest.TestCase):
    def test_percentage_change(self):
        self.assertEqual(percentage_change(100, 125), 25.0)
        self.assertEqual(percentage_change(100, 75), -25.0)

    def test_zero_baseline_is_unknown(self):
        self.assertIsNone(percentage_change(0, 100))
        self.assertIsNone(percentage_change(None, 100))

    def test_status_is_descriptive(self):
        self.assertEqual(descriptive_status(12.5, "omzet"), "omzet_naik")
        self.assertEqual(descriptive_status(-5, "profit"), "profit_turun")
        self.assertEqual(descriptive_status(0, "qty"), "qty_tetap")


if __name__ == "__main__":
    unittest.main()
