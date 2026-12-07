"""A built day's sanity check: prints its stats as JSON, and exits non-zero
when the table looks broken (too few flights, or core columns empty), so a
bad day is never released."""

import argparse
import json
import subprocess
import sys

MIN_FLIGHTS = 5000

ap = argparse.ArgumentParser()
ap.add_argument("parquet")
ap.add_argument("--duckdb", default="duckdb")
args = ap.parse_args()
sql = f"""
LOAD spatial;
SET TimeZone = 'UTC';
SELECT
  count(*) AS flights,
  count(DISTINCT hex) AS aircraft,
  round(avg((callsign IS NOT NULL)::INT), 3) AS with_callsign,
  round(avg((flight_number IS NOT NULL)::INT), 3) AS with_flight_number,
  round(avg((departure_airport IS NOT NULL)::INT), 3) AS with_departure_airport,
  round(avg((arrival_airport IS NOT NULL)::INT), 3) AS with_arrival_airport,
  round(avg((departure_airport IS NOT NULL AND arrival_airport IS NOT NULL)::INT), 3) AS with_both_airports,
  round(avg(len(line_times)), 1) AS mean_line_vertices,
  min(departure_time)::VARCHAR AS first_departure,
  max(arrival_time)::VARCHAR AS last_arrival
FROM '{args.parquet}'
"""
out = subprocess.run([args.duckdb, "-json", "-c", sql], check=True, capture_output=True, text=True).stdout
stats = json.loads(out)[0]
print(json.dumps(stats, indent=1))
if stats["flights"] < MIN_FLIGHTS or stats["with_callsign"] < 0.5:
    print(f"refusing: {stats}", file=sys.stderr)
    sys.exit(1)
