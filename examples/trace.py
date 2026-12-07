"""A flight's full-resolution trace from adsb.lol's own archive, by the byte
range its row points to. Standard library only.

    python3 examples/trace.py 2026-11-22 UA1

Uses DuckDB (the `duckdb` CLI) to look the flight up; the trace itself is one
HTTP range request into the day's archive release on GitHub.
"""

import gzip
import json
import subprocess
import sys
import urllib.request

day, number = sys.argv[1], sys.argv[2]
flights = f"https://github.com/Shane98c/adsb-geoparquet/releases/download/v{day}/flights.parquet"
meta = json.load(urllib.request.urlopen(f"https://github.com/Shane98c/adsb-geoparquet/releases/download/v{day}/meta.json"))
row = json.loads(
    subprocess.run(
        ["duckdb", "-json", "-c", f"SELECT archive_part, trace_offset, trace_size, trace_spans_parts, departure_time, arrival_time FROM '{flights}' WHERE flight_number = '{number}' LIMIT 1"],
        check=True, capture_output=True, text=True,
    ).stdout
)[0]
parts = meta["source"]["parts"]
i = next(k for k, p in enumerate(parts) if p["name"] == row["archive_part"])
start, size = row["trace_offset"], row["trace_size"]
chunks = []
while size > 0:
    part = parts[i]
    end = min(part["size"], start + size) - 1
    req = urllib.request.Request(part["url"], headers={"Range": f"bytes={start}-{end}"})
    chunks.append(urllib.request.urlopen(req).read())
    size -= end - start + 1
    start, i = 0, i + 1
data = json.loads(gzip.decompress(b"".join(chunks)))
# The trace covers the aircraft's whole day; keep this flight's stretch.
from datetime import datetime
t0 = datetime.fromisoformat(row["departure_time"]).timestamp()
t1 = datetime.fromisoformat(row["arrival_time"]).timestamp()
points = [p for p in data["trace"] if t0 <= data["timestamp"] + p[0] <= t1]
print(f"{data.get('r')} {data.get('t')}: {len(points)} points from {row['departure_time']} to {row['arrival_time']}")
print("first:", points[0][:6])
print("last: ", points[-1][:6])
