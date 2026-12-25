import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
from release_parts import parts  # noqa: E402


def asset(name, size, state="uploaded"):
    return {"name": name, "size": size, "state": state, "browser_download_url": name}


class ReleasePartsTest(unittest.TestCase):
    def test_split_only(self):
        got = parts([asset("x.tar.ab", 5), asset("x.tar.aa", 10), asset("notes.txt", 1)])
        self.assertEqual([a["name"] for a in got], ["x.tar.aa", "x.tar.ab"])

    def test_whole_only(self):
        self.assertEqual([a["name"] for a in parts([asset("x.tar", 7)])], ["x.tar"])

    def test_both_takes_the_larger(self):
        # v2024.03.22: a partial whole tar beside the full split upload.
        got = parts([asset("x.tar", 251740160), asset("x.tar.aa", 2000000000), asset("x.tar.ab", 8207360)])
        self.assertEqual([a["name"] for a in got], ["x.tar.aa", "x.tar.ab"])
        got = parts([asset("x.tar", 3000000000), asset("x.tar.aa", 2000000000), asset("x.tar.ab", 8207360)])
        self.assertEqual([a["name"] for a in got], ["x.tar"])

    def test_split_still_uploading(self):
        full = 2_000_000_000
        self.assertEqual(parts([asset("x.tar.aa", full)]), [])
        self.assertEqual(parts([asset("x.tar.aa", full), asset("x.tar.ab", full)]), [])
        self.assertEqual(parts([asset("x.tar.aa", full), asset("x.tar.ab", 9, state="starter")]), [])
        self.assertEqual(len(parts([asset("x.tar.aa", full), asset("x.tar.ab", full), asset("x.tar.ac", 9)])), 3)

    def test_split_missing_a_part(self):
        self.assertEqual(parts([asset("x.tar.ab", 9)]), [])
        self.assertEqual(parts([asset("x.tar.aa", 2_000_000_000), asset("x.tar.ac", 9)]), [])

    def test_whole_beside_an_unfinished_split(self):
        self.assertEqual(parts([asset("x.tar", 251740160), asset("x.tar.aa", 2_000_000_000)]), [])

    def test_whole_still_uploading(self):
        self.assertEqual(parts([asset("x.tar", 7, state="starter")]), [])

    def test_none(self):
        self.assertEqual(parts([asset("readme.md", 1)]), [])


if __name__ == "__main__":
    unittest.main()
