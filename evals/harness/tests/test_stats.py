"""The statistics reproduce DESIGN.md 2.3: Wilson to 0.1 point, the bootstraps within 1 point
(seed 1, 10,000 resamples)."""

from __future__ import annotations

import unittest

from evals.harness import stats

# The worked example: 15 questions, 8 towns each; broken towns per question.
SYSTEM_A = [0, 0, 1, 0, 3, 0, 1, 5, 0, 2, 0, 0, 4, 1, 7]  # 24 of 120
SYSTEM_B = [0, 0, 0, 0, 1, 0, 1, 2, 0, 1, 0, 0, 2, 0, 3]  # 10 of 120


def clusters(broken: list[int], towns: int = 8) -> list[tuple[int, int]]:
    return [(count, towns) for count in broken]


def points(interval) -> list[float]:
    return [100 * value for value in interval]


class Wilson(unittest.TestCase):
    def test_design_table(self):
        for successes, n, low, high in [(24, 120, 13.8, 28.0), (12, 100, 7.0, 19.8), (0, 15, 0.0, 20.4),
                                         (14, 15, 70.2, 98.8)]:
            with self.subTest(f"{successes} of {n}"):
                got = points(stats.wilson(successes, n))
                self.assertAlmostEqual(got[0], low, delta=0.1)
                self.assertAlmostEqual(got[1], high, delta=0.1)

    def test_edges(self):
        self.assertIsNone(stats.wilson(0, 0))
        self.assertEqual(stats.wilson(15, 15)[1], 1.0)
        with self.assertRaises(ValueError):
            stats.wilson(3, 2)


class WilsonShare(unittest.TestCase):
    """Wilson for a share over n tries, the share not always a whole count of them."""

    def test_whole_counts_give_wilson(self):
        for successes, n in [(0, 15), (14, 15), (1, 2), (2, 2), (0, 1)]:
            with self.subTest(f"{successes} of {n}"):
                self.assertEqual(stats.wilson_share(successes / n, n), stats.wilson(successes, n))

    def test_none_of_two_questions_is_far_from_certain(self):
        low, high = points(stats.wilson_share(0.0, 2))
        self.assertEqual(low, 0.0)
        self.assertAlmostEqual(high, 65.8, delta=0.1)

    def test_a_share_in_between_lies_inside(self):
        low, high = stats.wilson_share(0.375, 1)  # 3 of 8 towns, one question
        self.assertLess(low, 0.375)
        self.assertGreater(high, 0.375)
        self.assertGreater(high - low, 0.8)  # one question says little

    def test_edges(self):
        self.assertIsNone(stats.wilson_share(0.5, 0))
        with self.assertRaises(ValueError):
            stats.wilson_share(1.5, 4)


class NoVariation(unittest.TestCase):
    def test_every_question_the_same(self):
        for name, clusters in [("no event", [(0, 8), (0, 10)]), ("all events", [(8, 8), (3, 3)]),
                               ("one question", [(3, 8)]), ("the same share", [(1, 2), (2, 4), (0, 0)]),
                               ("float sums", [(0.1 + 0.2, 2), (0.15, 1)])]:
            with self.subTest(name):
                self.assertTrue(stats.no_variation(clusters))

    def test_questions_that_differ(self):
        self.assertFalse(stats.no_variation([(0, 8), (1, 8)]))
        self.assertFalse(stats.no_variation(clusters(SYSTEM_A)))

    def test_nothing_counted(self):
        self.assertFalse(stats.no_variation([]))
        self.assertFalse(stats.no_variation([(0, 0)]))

    def test_then_every_resample_gives_the_same_value(self):
        """Why the bootstrap is not used there: its interval has zero width."""
        for clusters_ in ([(0, 8), (0, 10)], [(8, 8), (3, 3)], [(3, 8)]):
            with self.subTest(clusters_):
                low, high = stats.cluster_bootstrap(clusters_, resamples=200)
                self.assertAlmostEqual(low, high)


class ClusterBootstrap(unittest.TestCase):
    def test_design_example(self):
        self.assertAlmostEqual(stats.ratio(clusters(SYSTEM_A)), 0.2)
        low, high = points(stats.cluster_bootstrap(clusters(SYSTEM_A), resamples=10_000, seed=1))
        self.assertAlmostEqual(low, 7.5, delta=1.0)
        self.assertAlmostEqual(high, 34.2, delta=1.0)

    def test_about_twice_as_wide_as_wilson(self):
        """Towns are not independent tries: resampling questions widens the interval."""
        boot = stats.cluster_bootstrap(clusters(SYSTEM_A))
        naive = stats.wilson(24, 120)
        self.assertGreater(boot[1] - boot[0], 1.7 * (naive[1] - naive[0]))

    def test_pooled_not_averaged(self):
        """1 of 1 and 0 of 9: pooled 10%, while the average of the two shares would be 50%."""
        self.assertAlmostEqual(stats.ratio([(1, 1), (0, 9)]), 0.1)

    def test_same_seed_same_interval(self):
        self.assertEqual(stats.cluster_bootstrap(clusters(SYSTEM_A), seed=7),
                         stats.cluster_bootstrap(clusters(SYSTEM_A), seed=7))

    def test_nothing_to_resample(self):
        self.assertIsNone(stats.cluster_bootstrap([]))
        self.assertIsNone(stats.cluster_bootstrap([(0, 0), (0, 0)]))

    def test_a_question_with_no_towns_counts_nothing(self):
        low, high = stats.cluster_bootstrap([(0, 0), (1, 2), (1, 2)], resamples=2_000)
        self.assertEqual((low, high), (0.5, 0.5))


class PairedDifference(unittest.TestCase):
    def test_design_example(self):
        difference, low, high = stats.paired_difference(clusters(SYSTEM_A), clusters(SYSTEM_B))
        self.assertAlmostEqual(100 * difference, 11.7, delta=0.05)
        self.assertAlmostEqual(100 * low, 4.2, delta=1.0)
        self.assertAlmostEqual(100 * high, 20.0, delta=1.0)
        self.assertGreater(low, 0)  # excludes 0: B really is better

    def test_pairs_must_match(self):
        with self.assertRaises(ValueError):
            stats.paired_difference([(0, 1)], [(0, 1), (1, 1)])

    def test_same_system_differs_by_nothing(self):
        self.assertEqual(stats.paired_difference(clusters(SYSTEM_A), clusters(SYSTEM_A)), (0.0, 0.0, 0.0))


class Spread(unittest.TestCase):
    def test_median_and_slowest(self):
        seconds = [float(s) for s in range(1, 21)]
        self.assertEqual(stats.median(seconds), 10.5)
        self.assertAlmostEqual(stats.slowest_share(seconds), 19.05)
        self.assertIsNone(stats.median([]))


if __name__ == "__main__":
    unittest.main()
