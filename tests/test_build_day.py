"""Which adsb.lol release build_day.sh takes, with a stand-in for curl that
answers GitHub's API from a folder of release JSON files."""

import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(__file__), "..", "pipeline", "build_day.sh")
CURL = """#!/usr/bin/env bash
while [ $# -gt 0 ]; do
  case "$1" in -o) out="$2"; shift ;; esac
  url="$1"; shift
done
if [ -f "$RELEASES/${url##*/}" ]; then cp "$RELEASES/${url##*/}" "$out"; printf 200; else echo '{}' >"$out"; printf 404; fi
"""
FULL = 2_000_000_000
TODAY = datetime.datetime.now(datetime.timezone.utc).date()
PAST = datetime.date(2026, 11, 22)


class BuildDayTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        for name in ("bin", "ref", "releases", "archive"):
            os.mkdir(f"{self.dir}/{name}")
        with open(f"{self.dir}/bin/curl", "w") as f:
            f.write(CURL)
        os.chmod(f"{self.dir}/bin/curl", 0o755)
        for name in ("airports.csv", "airlines.csv", "routes.csv"):
            with open(f"{self.dir}/ref/{name}", "w") as f:
                f.write("x\n")

    def release(self, day, instance, *sizes):
        """A release split into parts of these sizes, whose archive is junk."""
        tag = f"v{day:%Y.%m.%d}-planes-readsb-{instance}"
        assets = [{"name": f"{tag}.tar.a{chr(97 + i)}", "size": size, "state": "uploaded", "browser_download_url": "x"} for i, size in enumerate(sizes)]
        for a in assets:
            with open(f"{self.dir}/archive/{a['name']}", "w") as f:
                f.write("junk")
        with open(f"{self.dir}/releases/{tag}", "w") as f:
            json.dump({"assets": assets}, f)

    def build(self, day):
        """The exit code, and the instance whose archive was read, if any."""
        env = {
            **os.environ,
            "PATH": f"{self.dir}/bin:{os.environ['PATH']}",
            "RELEASES": f"{self.dir}/releases",
            "REF": f"{self.dir}/ref",
            "ARCHIVE_DIR": f"{self.dir}/archive",
            "PYTHON": sys.executable,
        }
        code = subprocess.run(["bash", SCRIPT, str(day), f"{self.dir}/out"], env=env, capture_output=True).returncode
        try:
            with open(f"{self.dir}/out/{day}/parts.json") as f:
                return code, json.load(f)[0]["name"].split("readsb-")[1].split(".")[0]
        except FileNotFoundError:
            return code, None

    def test_no_release(self):
        self.assertEqual(self.build(PAST), (10, None))

    def test_finished_production_release(self):
        for day in (PAST, TODAY):
            self.release(day, "prod-0", FULL, 9)
            self.assertEqual(self.build(day)[1], "prod-0")

    def test_production_release_still_uploading(self):
        for sizes in ((), (FULL,)):
            for day in (PAST, TODAY):
                self.release(day, "prod-0", *sizes)
                self.release(day, "staging-0", FULL, 9)
                self.assertEqual(self.build(day), (10, None))

    def test_stand_in_waits_for_production(self):
        for day in (PAST, TODAY):
            self.release(day, "staging-0", FULL, 9)
        self.assertEqual(self.build(TODAY), (10, None))
        self.assertEqual(self.build(PAST)[1], "staging-0")

    def test_near_empty_production_release(self):
        for day in (PAST, TODAY):
            self.release(day, "prod-0", 174000)
            self.release(day, "staging-0", FULL, 9)
        self.assertEqual(self.build(TODAY), (10, None))
        self.assertEqual(self.build(PAST)[1], "staging-0")


if __name__ == "__main__":
    unittest.main()
