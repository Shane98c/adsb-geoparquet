import json
import os
import subprocess
import sys
import unittest

SCRIPT = os.path.join(os.path.dirname(__file__), "..", "pipeline", "manifest.py")


def manifest(tags, mirror=None):
    env = {k: v for k, v in os.environ.items() if k != "MIRROR_URL"}
    if mirror is not None:
        env["MIRROR_URL"] = mirror
    out = subprocess.run([sys.executable, SCRIPT, "o/r"], input=tags, capture_output=True, text=True, env=env, check=True)
    return json.loads(out.stdout)["days"]


class ManifestTest(unittest.TestCase):
    def test_days_sorted_and_tags_filtered(self):
        days = manifest("v2026-11-23\nmanifest\nv2026-11-22\nv2026-11-22\n")
        self.assertEqual([d["date"] for d in days], ["2026-11-22", "2026-11-23"])
        self.assertEqual(days[0]["flights"], "https://github.com/o/r/releases/download/v2026-11-22/flights.parquet")
        self.assertNotIn("mirror", days[0])

    def test_mirror_urls(self):
        days = manifest("v2026-11-22\n", mirror="https://example.org/")
        self.assertEqual(
            days[0]["mirror"],
            {
                "flights": "https://example.org/flights/date=2026-11-22/flights.parquet",
                "meta": "https://example.org/flights/date=2026-11-22/meta.json",
            },
        )


if __name__ == "__main__":
    unittest.main()
