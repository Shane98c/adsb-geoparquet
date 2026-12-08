import gzip
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))
import index_day  # noqa: E402


class StubDay:
    def flights(self, data, offset, size):
        yield {"hex": data["icao"], "offset": offset}


class IndexBatchTest(unittest.TestCase):
    def setUp(self):
        index_day.WORKER_DAY = StubDay()

    def test_damaged_traces_are_skipped_not_fatal(self):
        good = gzip.compress(json.dumps({"icao": "abc123", "trace": []}).encode())
        # 2025-10-15: a gzip member whose deflate stream is damaged raises zlib.error.
        damaged = good[:10] + bytes(b ^ 0xFF for b in good[10:30]) + good[30:]
        truncated = good[: len(good) // 2]
        aircraft, skipped, lines = index_day.index_batch([(good, 0, len(good)), (damaged, 1, 1), (truncated, 2, 2), (b"not json", 3, 3)])
        self.assertEqual((aircraft, skipped), (1, 3))
        self.assertEqual([json.loads(line)["hex"] for line in lines], ["abc123"])


if __name__ == "__main__":
    unittest.main()
