"""Join the flights that 00:00 UTC cut in two: for each flight seen until
the end of day A whose aircraft is seen again from the start of day B (the
next day), close by, each half gets the other's airport for its unseen end
and the other's flight_id (`continues_to`, `continues_from`).

    python3 stitch.py A/flights.parquet B/flights.parquet

Both files are rewritten in place. Running it again is harmless.
"""

import argparse
import os
import subprocess

GAP_S = 900
REACH_KM = 300

ap = argparse.ArgumentParser()
ap.add_argument("a")
ap.add_argument("b")
ap.add_argument("--duckdb", default="duckdb")
args = ap.parse_args()

ARR = ["arrival_airport", "arrival_airport_iata", "arrival_airport_name", "arrival_country", "arrival_airport_km", "arrival_seen"]
DEP = [c.replace("arrival", "departure") for c in ARR]


def taken(cols, frm):
    return ", ".join(f"CASE WHEN p.pair AND x.{cols[0]} IS NULL THEN {frm}.{c} ELSE x.{c} END AS {c}" for c in cols)


sql = f"""
LOAD spatial;
SET TimeZone = 'UTC';
CREATE TEMP TABLE a AS SELECT * FROM read_parquet('{args.a}');
CREATE TEMP TABLE b AS SELECT * FROM read_parquet('{args.b}');
CREATE TEMP TABLE pairs AS
  SELECT a.flight_id AS a_id, b.flight_id AS b_id, true AS pair
  FROM a JOIN b ON a.hex = b.hex
  WHERE a.ends_at_day_edge AND b.starts_at_day_edge
    AND epoch(b.departure_time) - epoch(a.arrival_time) BETWEEN 0 AND {GAP_S}
    AND 12742 * asin(sqrt(
      pow(sin(radians(b.departure_lat - a.arrival_lat) / 2), 2) +
      cos(radians(a.arrival_lat)) * cos(radians(b.departure_lat)) * pow(sin(radians(b.departure_lon - a.arrival_lon) / 2), 2)
    )) < {REACH_KM}
  QUALIFY row_number() OVER (PARTITION BY a.flight_id ORDER BY b.departure_time) = 1;
COPY (
  SELECT x.* REPLACE ({taken(ARR, 'nb')}, CASE WHEN p.pair THEN p.b_id ELSE x.continues_to END AS continues_to)
  FROM a x LEFT JOIN pairs p ON p.a_id = x.flight_id LEFT JOIN b nb ON nb.flight_id = p.b_id
  ORDER BY x.departure_time, x.hex
) TO '{args.a}.new' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 20000);
COPY (
  SELECT x.* REPLACE ({taken(DEP, 'pa')}, CASE WHEN p.pair THEN p.a_id ELSE x.continues_from END AS continues_from)
  FROM b x LEFT JOIN pairs p ON p.b_id = x.flight_id LEFT JOIN a pa ON pa.flight_id = p.a_id
  ORDER BY x.departure_time, x.hex
) TO '{args.b}.new' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 20000);
SELECT count(*) AS stitched FROM pairs;
"""
out = subprocess.run([args.duckdb, "-csv", "-noheader", "-c", sql], check=True, capture_output=True, text=True).stdout.strip()
os.replace(f"{args.a}.new", args.a)
os.replace(f"{args.b}.new", args.b)
print(f"stitched {out} flights across midnight")
