import unittest

from summarize22 import interaction, paired_tool, reference


class Comparisons(unittest.TestCase):
    def test_matched_denominators(self):
        # Common task only. A passing unpaired target must not inflate the estimate.
        h0 = {1: .5, 2: 0}
        groups = {"H0+R": {1: 1, 2: 0}, "T-S": {1: 0, 2: 1}, "T-S+R": {1: 1}}
        self.assertEqual(interaction(groups, h0, "T-S", "T-S+R"), (1, 50.0))
        self.assertEqual(interaction(groups, h0, "A-only", "A+R"), (0, None))

    def test_use_comparison(self):
        self.assertEqual(paired_tool({1: True, 2: False, 4: True},
                                     {1: True, 2: True, 3: True}), (1, 0, 1, 0))

    def test_h0_is_same_panel(self):
        for m, count in (("flash", 32), ("plus", 46)):
            h0 = reference(m)
            self.assertEqual(len(h0), 19)
            self.assertNotIn(("train2", 10), h0)
            self.assertEqual(sum(sum(r["official_resolved"] for r in rows)
                                 for rows in h0.values()), count)


if __name__ == "__main__":
    unittest.main()
