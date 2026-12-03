import unittest
from gamebench.stats import interval, expected_cluster_size


class StatsTest(unittest.TestCase):
    def test_negative_effects_are_not_clipped(self):
        self.assertEqual(interval([-2.0, -2.0, -2.0], 100, 42), (-2.0, -2.0))
        self.assertEqual(interval([1.0], 100, 42), (None, None))

    def test_mirrored_seats_belong_to_one_cluster(self):
        self.assertEqual(
            expected_cluster_size({"mode": "shared", "probe_games": 7}, {}), 14
        )
        c = {
            "mode": "switch",
            "schedules": {"AB": {"at": 10}},
            "games_per_sequence": 30,
        }
        self.assertEqual(
            expected_cluster_size(c, {"schedule": "AB", "phase": "pre"}), 20
        )
        self.assertEqual(
            expected_cluster_size(c, {"schedule": "AB", "phase": "post"}), 40
        )
