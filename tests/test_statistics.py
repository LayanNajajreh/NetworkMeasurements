import math
import unittest

from app.core.statistics import percentile_nearest_rank, summarize


class SummarizeTest(unittest.TestCase):
    def test_blueprint_dataset(self):
        s = summarize([1, 2, 3, 4, 100])
        self.assertEqual(s["n"], 5)
        self.assertEqual(s["min"], 1)
        self.assertEqual(s["max"], 100)
        self.assertAlmostEqual(s["mean"], 22.0)
        self.assertEqual(s["median"], 3)
        # sum of squared deviations = 441 + 400 + 361 + 324 + 6084 = 7610; / (n-1) = 1902.5
        self.assertAlmostEqual(s["stddev"], math.sqrt(1902.5))
        self.assertEqual(s["p95"], 100)   # rank ceil(4.75) = 5

    def test_even_median_and_order_independence(self):
        self.assertEqual(summarize([4, 1, 3, 2])["median"], 2.5)

    def test_single_value_has_no_stddev(self):
        s = summarize([7])
        self.assertEqual((s["min"], s["max"], s["mean"], s["median"], s["p95"]), (7, 7, 7, 7, 7))
        self.assertIsNone(s["stddev"])

    def test_empty_and_none_values(self):
        self.assertIsNone(summarize([]))
        self.assertIsNone(summarize([None, None]))
        self.assertEqual(summarize([None, 2.0])["n"], 1)

    def test_nearest_rank_p95(self):
        self.assertEqual(percentile_nearest_rank(list(range(1, 21)), 95), 19)
        self.assertEqual(percentile_nearest_rank(list(range(1, 101)), 95), 95)
        self.assertEqual(percentile_nearest_rank([5], 95), 5)

    def test_fields_filter(self):
        s = summarize([1, 2, 3], fields=("max", "mean"))
        self.assertEqual(s["n"], 3)
        self.assertEqual(s["max"], 3)
        self.assertIsNone(s["min"])
        self.assertIsNone(s["p95"])


if __name__ == "__main__":
    unittest.main()
