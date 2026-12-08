"""Regression cases for index_day.py on synthetic readsb traces.

    python3 -m unittest discover -s tests
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
import index_day  # noqa: E402

DAY_START = 1795305600  # 2026-11-22T00:00:00Z


class NoAirports:
    by_code = {}

    def nearest(self, lat, lon, within_km, on_ground):
        return None


def point(t, lat, lon, alt, gs=450, vrate=0):
    """A readsb trace point at t seconds after midnight."""
    return [t, lat, lon, alt, gs, 90.0, 0, vrate, None, "adsb_icao", alt if isinstance(alt, int) else None]


def flights(points):
    day = index_day.Day("2026-11-22", [{"name": "x.tar.aa", "size": 10**10}], NoAirports(), {}, {})
    return list(day.flights({"icao": "abc123", "timestamp": DAY_START, "trace": points}, 0, 100))


def cruise(t0, t1, lat, lon0, alt=35000, step=30, km_per_s=0.23, vrate=0):
    """Straight eastward flight from t0 to t1."""
    return [point(t, lat, lon0 + (t - t0) * km_per_s / 85.0, alt, vrate=vrate) for t in range(t0, t1, step)]


class Splitting(unittest.TestCase):
    def test_descent_continuing_across_a_gap_is_one_flight(self):
        # Descending through 27,750 ft, unseen for 18 minutes on an approach
        # that doubles back, then seen still descending through 12,875 ft.
        before = cruise(36000, 39600, 20.0, -110.0, alt=30000, vrate=-1500)
        last = before[-1]
        after = [point(39600 + 1100 + 30 * k, 20.0, last[2] + 0.3 + 0.01 * k, 12875 - 50 * k, gs=280, vrate=-1200) for k in range(40)]
        rows = flights(before + after)
        self.assertEqual(len(rows), 1)

    def test_turnaround_at_an_unseen_airport_splits(self):
        before = cruise(36000, 39600, 20.0, -110.0, alt=9000, vrate=-1500)
        last = before[-1]
        after = [point(39600 + 3600 + 30 * k, 20.0, last[2] + 0.2 + 0.01 * k, 9000 + 60 * k, vrate=1800) for k in range(60)]
        rows = flights(before + after)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["end_reason"], "gap_stopped")
        self.assertEqual(rows[1]["start_reason"], "gap_stopped")

    def test_ocean_crossing_out_of_coverage_is_one_flight(self):
        before = cruise(36000, 39600, 50.0, -50.0)
        after = cruise(39600 + 7200, 39600 + 10800, 50.0, before[-1][2] + 7200 * 0.23 / 85.0)
        self.assertEqual(len(flights(before + after)), 1)

    def test_stale_ground_fix_does_not_mark_the_start(self):
        ground = [point(36000, 20.0, -110.0, "ground", gs=0)]
        air = cruise(36000 + 958, 40000, 20.0, -110.0)
        rows = flights(ground + air)
        self.assertEqual(rows[0]["start_reason"], "appeared")

    def test_ground_fix_soon_after_is_the_landing(self):
        air = cruise(36000, 40000, 20.0, -110.0, alt=3000)
        ground = [point(40000 + 120, 20.0, air[-1][2] + 0.01, "ground", gs=0)]
        rows = flights(air + ground)
        self.assertEqual(rows[0]["end_reason"], "ground")


class Lines(unittest.TestCase):
    def test_line_ends_at_the_arrival_time_with_repeated_positions(self):
        air = cruise(36000, 40000, 20.0, -110.0)
        tail = [point(40000 + 30 * k, air[-1][1], air[-1][2], 35000) for k in range(1, 20)]
        row = flights(air + tail)[0]
        self.assertEqual(row["line_times"][-1], row["arrival_time"])
        self.assertNotIn(True, row["line_unseen"])

    def test_gap_marks_agree_with_max_gap(self):
        air = cruise(36000, 38000, 20.0, -110.0)
        later = cruise(38000 + 300, 40000, 20.0, air[-1][2] + 300.4 * 0.23 / 85.0)
        later = [[p[0] + 0.4] + p[1:] for p in later]
        row = flights(air + later)[0]
        self.assertGreater(row["max_gap_s"], 300)
        self.assertIn(True, row["line_unseen"])

    def test_line_starting_on_the_antimeridian_has_no_empty_part(self):
        parts, times, alts, unseen = index_day.split_antimeridian(
            [(0, 10.0, 180.0, 30000, False), (60, 10.1, -179.5, 30000, False), (120, 10.2, -179.0, 30000, False)]
        )
        self.assertEqual(len(parts), 1)
        self.assertEqual(len(times), 3)

    def test_crossing_splits_with_aligned_arrays(self):
        parts, times, alts, unseen = index_day.split_antimeridian(
            [(0, 37.0, 170.0, 30000, False), (100, 38.0, -170.0, 30000, True), (200, 39.0, -160.0, 30000, False)]
        )
        self.assertEqual([len(p) for p in parts], [2, 3])
        self.assertEqual(len(times), 5)
        self.assertEqual(len(unseen), 5)

    def test_out_and_back_keeps_the_far_point(self):
        self.assertIn(1, index_day.simplify([(0, 0), (0, 0.05), (0, 0.001)], 0.5))


if __name__ == "__main__":
    unittest.main()
