import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

PIPELINE = os.path.join(os.path.dirname(__file__), "..", "pipeline")
sys.path.insert(0, PIPELINE)
from meta import incomplete  # noqa: E402

STATS = {"flights": 150000, "with_callsign": 0.98}
# Half-hourly departures of real days: a quiet, complete one, and one whose
# archive stops short of midnight.
CHRISTMAS_2025 = [
    1970, 2149, 1893, 1781, 1694, 1551, 1485, 1309, 1271, 1174, 1271, 1286, 1308, 1159, 1147, 1173,
    1255, 1173, 1292, 1263, 1255, 1405, 1753, 1637, 1812, 1605, 1878, 1817, 2048, 1922, 1982, 1824,
    1973, 1993, 2028, 1922, 2018, 1910, 1945, 1859, 1950, 1922, 1792, 1699, 1791, 1773, 1857, 1537,
]  # fmt: skip
DECEMBER_18_2026 = [
    3121, 3026, 2825, 2603, 2413, 2219, 2130, 1953, 1943, 1747, 2015, 1910, 2002, 1927, 1880, 1828,
    1967, 2085, 2165, 2200, 2278, 2308, 2516, 2649, 2837, 3003, 3329, 3693, 4007, 4246, 4371, 4453,
    4126, 4553, 4292, 4472, 4365, 4440, 4360, 4457, 4216, 4127, 3790, 3417, 2947, 2283, 1546, 304,
]  # fmt: skip


class IncompleteTest(unittest.TestCase):
    def test_quiet_holiday_is_complete(self):
        self.assertIsNone(incomplete(STATS, CHRISTMAS_2025))

    def test_archive_that_stops_early(self):
        note = incomplete(STATS, DECEMBER_18_2026)
        self.assertIn("1 of the day's 48 half hours, the first from 23:30 UTC", note)

    def test_outage_during_the_day(self):
        self.assertIn("3 of the day's 48 half hours, the first from 14:30 UTC", incomplete(STATS, CHRISTMAS_2025[:29] + [0, 0, 0] + CHRISTMAS_2025[32:]))

    def test_thin_release(self):
        self.assertIn("4,000 flights", incomplete({**STATS, "flights": 4000}, CHRISTMAS_2025))
        self.assertIn("36% with a callsign", incomplete({**STATS, "with_callsign": 0.36}, CHRISTMAS_2025))
        self.assertIn("0% with a callsign", incomplete({**STATS, "with_callsign": None}, CHRISTMAS_2025))


@unittest.skipUnless(shutil.which("duckdb"), "needs the DuckDB CLI")
class MetaFileTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        for name in ("airports.csv", "airlines.csv", "routes.csv"):
            open(f"{self.dir}/{name}", "w").close()
        with open(f"{self.dir}/parts.json", "w") as f:
            f.write("[]")

    def flights(self, last_minute):
        """A flight every 10 seconds up to last_minute, and 5,000 already in
        the air at midnight."""
        subprocess.run(
            [
                "duckdb",
                "-c",
                f"""
                SET TimeZone = 'UTC';
                COPY (
                  SELECT i::VARCHAR AS hex, 'ABC1' AS callsign, NULL AS flight_number, NULL AS departure_airport, NULL AS arrival_airport,
                         NULL AS continues_from, NULL AS continues_to, [1, 2] AS line_times, i < 0 AS starts_at_day_edge,
                         TIMESTAMPTZ '2026-12-18 00:00:00+00' + to_seconds(greatest(i, 0) * 10) AS departure_time,
                         departure_time + INTERVAL 1 MINUTE AS arrival_time
                  FROM range(-5000, {last_minute} * 6) t(i)
                ) TO '{self.dir}/flights.parquet' (FORMAT parquet)
                """,
            ],
            check=True,
            capture_output=True,
        )

    def meta(self, *args):
        subprocess.run([sys.executable, f"{PIPELINE}/meta.py", self.dir, *args], check=True, capture_output=True)
        with open(f"{self.dir}/meta.json") as f:
            return json.load(f)

    def build(self, release="v2026.12.18-planes-readsb-prod-0"):
        return self.meta("--day", "2026-12-18", "--repo", "o/r", "--release", release, "--ref", self.dir, "--commit", "c", "--seconds", "1")

    def test_complete_day(self):
        self.flights(1440)
        self.assertEqual(self.build()["source"]["partial"], False)
        meta = self.meta("--refresh")
        self.assertEqual((meta["source"]["partial"], meta["source"]["note"]), (False, None))

    def test_early_stop_is_partial_at_build_and_after_refresh(self):
        self.flights(1410)
        built = self.build()["source"]
        self.assertTrue(built["partial"])
        self.assertIn("from 23:30 UTC", built["note"])
        self.assertEqual(self.meta("--refresh")["source"], built)

    def test_refresh_marks_a_day_built_without_the_rule(self):
        self.flights(1410)
        meta = self.build()
        meta["source"].update(partial=False, note=None)
        with open(f"{self.dir}/meta.json", "w") as f:
            json.dump(meta, f)
        self.assertTrue(self.meta("--refresh")["source"]["partial"])

    def test_mlat_only_release_keeps_its_note(self):
        self.flights(1410)
        self.build(release="v2026.12.18-planes-readsb-mlatonly-0")
        self.assertIn("MLAT-only", self.meta("--refresh")["source"]["note"])


if __name__ == "__main__":
    unittest.main()
