"""Join the flights that 00:00 UTC cut in two. A flight seen until the end of
day A and the same aircraft seen from the start of day B (the next day) are
one flight when each is the other's nearest in time, within a few minutes,
and close enough for the aircraft's speed to have covered the gap.

Each joined flight then gets one departure and one arrival, written to both
halves: for each end, the best of the two halves' own findings
(`departure_own`, `arrival_own`) by how it was seen (on the ground, then low
nearby, then from the schedule); on a tie, a known airport, then the half
that holds that end of the flight. The halves link to each other
(`continues_to`, `continues_from`). A midnight row in either file that no
longer has a partner goes back to its own findings, at its far end too
unless that end touches the other midnight, whose link decides it. Running
this again, or after a neighbour is rebuilt, gives the same result.

    python3 stitch.py A/flights.parquet B/flights.parquet

Both files are rewritten in place; it exits non-zero on any failure.
"""

import argparse
import os
import subprocess
import sys

GAP_S = 900
SLACK_KM = 20
MIN_KT = 250

ap = argparse.ArgumentParser()
ap.add_argument("a")
ap.add_argument("b")
ap.add_argument("--duckdb", default="duckdb")
args = ap.parse_args()

FIELDS = ["airport", "iata", "name", "country", "km", "seen"]
COLUMN = {"airport": "{end}_airport", "iata": "{end}_airport_iata", "name": "{end}_airport_name", "country": "{end}_country", "km": "{end}_airport_km", "seen": "{end}_seen"}
KV = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "to_parquet.sql")).read().split("KV_METADATA", 1)[1].split(");")[0].strip()


def as_struct(alias, end):
    return "{" + ", ".join(f"'{f}': {alias}.{COLUMN[f].format(end=end)}" for f in FIELDS) + "}"


def expand(chosen, end):
    return ", ".join(f"{chosen}.{f} AS {COLUMN[f].format(end=end)}" for f in FIELDS)


sql = f"""
INSTALL spatial;
LOAD spatial;
SET TimeZone = 'UTC';
CREATE MACRO evidence(seen) AS CASE seen WHEN 'ground' THEN 3 WHEN 'low' THEN 2 WHEN 'scheduled' THEN 1 ELSE 0 END;
CREATE TEMP TABLE a AS SELECT * FROM read_parquet('{args.a}');
CREATE TEMP TABLE b AS SELECT * FROM read_parquet('{args.b}');
CREATE TEMP TABLE candidates AS
  SELECT a.flight_id AS a_id, b.flight_id AS b_id,
         epoch(b.departure_time) - epoch(a.arrival_time) AS gap_s
  FROM a JOIN b ON a.hex = b.hex
  WHERE a.ends_at_day_edge AND b.starts_at_day_edge
    AND epoch(b.departure_time) - epoch(a.arrival_time) BETWEEN 0 AND {GAP_S}
    AND 12742 * asin(sqrt(
      pow(sin(radians(b.departure_lat - a.arrival_lat) / 2), 2) +
      cos(radians(a.arrival_lat)) * cos(radians(b.departure_lat)) * pow(sin(radians(b.departure_lon - a.arrival_lon) / 2), 2)
    )) <= greatest(coalesce(a.max_gs_kt, 0), coalesce(b.max_gs_kt, 0), {MIN_KT}) * 1.852
         * (epoch(b.departure_time) - epoch(a.arrival_time)) / 3600 * 1.2 + {SLACK_KM};
CREATE TEMP TABLE pairs AS
  SELECT a_id, b_id FROM (
    SELECT *, row_number() OVER (PARTITION BY a_id ORDER BY gap_s, b_id) AS ra,
              row_number() OVER (PARTITION BY b_id ORDER BY gap_s, a_id) AS rb
    FROM candidates
  ) WHERE ra = 1 AND rb = 1;
CREATE TEMP TABLE resolved AS
  SELECT p.a_id, p.b_id,
    CASE WHEN evidence(nb.departure_own.seen) > evidence(na.departure_own.seen)
           OR (evidence(nb.departure_own.seen) = evidence(na.departure_own.seen)
               AND na.departure_own.airport IS NULL AND nb.departure_own.airport IS NOT NULL)
         THEN nb.departure_own ELSE na.departure_own END AS dep,
    CASE WHEN evidence(na.arrival_own.seen) > evidence(nb.arrival_own.seen)
           OR (evidence(na.arrival_own.seen) = evidence(nb.arrival_own.seen)
               AND nb.arrival_own.airport IS NULL AND na.arrival_own.airport IS NOT NULL)
         THEN na.arrival_own ELSE nb.arrival_own END AS arr
  FROM pairs p JOIN a na ON na.flight_id = p.a_id JOIN b nb ON nb.flight_id = p.b_id;
COPY (
  SELECT * EXCLUDE (dep, arr, edge) REPLACE ({expand('dep', 'departure')}, {expand('arr', 'arrival')})
  FROM (
    SELECT x.* REPLACE (CASE WHEN r.a_id IS NOT NULL OR x.ends_at_day_edge THEN r.b_id ELSE x.continues_to END AS continues_to),
      x.ends_at_day_edge AS edge,
      CASE WHEN r.a_id IS NOT NULL THEN r.dep WHEN x.ends_at_day_edge AND NOT x.starts_at_day_edge THEN x.departure_own ELSE {as_struct('x', 'departure')} END AS dep,
      CASE WHEN r.a_id IS NOT NULL THEN r.arr WHEN x.ends_at_day_edge THEN x.arrival_own ELSE {as_struct('x', 'arrival')} END AS arr
    FROM a x LEFT JOIN resolved r ON r.a_id = x.flight_id
  )
  ORDER BY departure_time, hex
) TO '{args.a}.new' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 20000, KV_METADATA {KV});
COPY (
  SELECT * EXCLUDE (dep, arr, edge) REPLACE ({expand('dep', 'departure')}, {expand('arr', 'arrival')})
  FROM (
    SELECT x.* REPLACE (CASE WHEN r.b_id IS NOT NULL OR x.starts_at_day_edge THEN r.a_id ELSE x.continues_from END AS continues_from),
      x.starts_at_day_edge AS edge,
      CASE WHEN r.b_id IS NOT NULL THEN r.dep WHEN x.starts_at_day_edge THEN x.departure_own ELSE {as_struct('x', 'departure')} END AS dep,
      CASE WHEN r.b_id IS NOT NULL THEN r.arr WHEN x.starts_at_day_edge AND NOT x.ends_at_day_edge THEN x.arrival_own ELSE {as_struct('x', 'arrival')} END AS arr
    FROM b x LEFT JOIN resolved r ON r.b_id = x.flight_id
  )
  ORDER BY departure_time, hex
) TO '{args.b}.new' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 20000, KV_METADATA {KV});
SELECT count(*) FROM pairs;
"""
try:
    out = subprocess.run([args.duckdb, "-csv", "-noheader", "-c", sql], check=True, capture_output=True, text=True).stdout.strip()
except subprocess.CalledProcessError as e:
    print(e.stderr, file=sys.stderr)
    for f in (f"{args.a}.new", f"{args.b}.new"):
        if os.path.exists(f):
            os.remove(f)
    sys.exit(1)
os.replace(f"{args.a}.new", args.a)
os.replace(f"{args.b}.new", args.b)
print(f"stitched {out} flights across midnight")
