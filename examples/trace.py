"""A flight's full-resolution trace from adsb.lol's own archive, by the byte
range its row points to. Standard library plus the `duckdb` CLI.

    python3 examples/trace.py 2026-11-22 UA1                  # by flight number
    python3 examples/trace.py 2026-11-22 a1b2c3-1795350000    # by flight_id

A flight number can fly more than once a day; the candidates are listed and
one is picked by its flight_id. The trace is one HTTP range request into the
day's archive release on GitHub, or two when it spans two parts.
"""

import gzip
import json
import re
import subprocess
import sys
import urllib.request

day, wanted = sys.argv[1], sys.argv[2].strip()
if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or not re.fullmatch(r"[0-9a-z~]+-\d+|[A-Z0-9]{2,8}", wanted, re.I):
    sys.exit("usage: trace.py YYYY-MM-DD FLIGHT_NUMBER|FLIGHT_ID")
base = f"https://github.com/Shane98c/adsb-geoparquet/releases/download/v{day}"
column = "flight_id" if "-" in wanted else "flight_number"
rows = json.loads(
    subprocess.run(
        ["duckdb", "-json", "-c",
         "SET TimeZone = 'UTC'; SELECT flight_id, callsign, departure_airport_iata, arrival_airport_iata, "
         "epoch(departure_time)::BIGINT AS t0, epoch(arrival_time)::BIGINT AS t1, "
         f"archive_part, trace_offset, trace_size FROM '{base}/flights.parquet' WHERE {column} = '{wanted.upper() if column == 'flight_number' else wanted.lower()}' ORDER BY t0"],
        check=True, capture_output=True, text=True,
    ).stdout or "[]"
)
if len(rows) != 1:
    for r in rows:
        print(r["flight_id"], r["callsign"], r["departure_airport_iata"], "→", r["arrival_airport_iata"])
    sys.exit("no such flight" if not rows else "several flights match; pass one flight_id")
row = rows[0]
parts = json.load(urllib.request.urlopen(f"{base}/meta.json"))["source"]["parts"]
i = next(k for k, p in enumerate(parts) if p["name"] == row["archive_part"])
start, size, chunks = row["trace_offset"], row["trace_size"], []
while size > 0:
    end = min(parts[i]["size"], start + size) - 1
    req = urllib.request.Request(parts[i]["url"], headers={"Range": f"bytes={start}-{end}"})
    chunks.append(urllib.request.urlopen(req).read())
    size -= end - start + 1
    start, i = 0, i + 1
data = json.loads(gzip.decompress(b"".join(chunks)))
# The trace covers the aircraft's whole day; keep this flight's stretch (the
# row's times are whole seconds, so the bounds round outward).
points = [p for p in data["trace"] if row["t0"] <= data["timestamp"] + p[0] < row["t1"] + 1]
print(f"{data.get('r')} {data.get('t')} {row['callsign']}: {len(points)} points")
print("first:", points[0][:6])
print("last: ", points[-1][:6])
