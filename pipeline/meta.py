"""A built day's meta.json: its stats, where it came from, and its licence.
A day thinner than usual (adsb.lol's archive for it is incomplete) is
marked partial, with the reason; one too thin to be anything but a broken
build is refused (exits non-zero), so it's never released.

    python3 meta.py OUT/DAY --day D --repo R --release T --ref REF --commit C --seconds S
    python3 meta.py OUT/DAY --refresh     # after stitching: new stats and checksum
"""

import argparse
import hashlib
import json
import subprocess
import sys
import time

# Fewer flights than this, or under half with a callsign, and the day is
# marked partial; fewer than BROKEN_FLIGHTS and the build is refused.
MIN_FLIGHTS = 5000
MIN_CALLSIGN_SHARE = 0.5
BROKEN_FLIGHTS = 1000
LICENSE = {
    "name": "ODbL-1.0",
    "url": "https://opendatacommons.org/licenses/odbl/1-0/",
    "attribution": "Derived from the adsb.lol globe_history archive, (c) adsb.lol contributors. "
    "Airlines and scheduled routes: VRS standing data (CC0). Airports: OurAirports (public domain).",
}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def stats(parquet, duckdb):
    sql = f"""
    SET TimeZone = 'UTC';
    SELECT
      count(*) AS flights,
      count(DISTINCT hex) AS aircraft,
      round(avg((callsign IS NOT NULL)::INT), 3) AS with_callsign,
      round(avg((flight_number IS NOT NULL)::INT), 3) AS with_flight_number,
      round(avg((departure_airport IS NOT NULL)::INT), 3) AS with_departure_airport,
      round(avg((arrival_airport IS NOT NULL)::INT), 3) AS with_arrival_airport,
      round(avg((departure_airport IS NOT NULL AND arrival_airport IS NOT NULL)::INT), 3) AS with_both_airports,
      count(*) FILTER (WHERE continues_from IS NOT NULL OR continues_to IS NOT NULL) AS stitched,
      round(avg(len(line_times)), 1) AS mean_line_vertices,
      strftime(min(departure_time), '%Y-%m-%dT%H:%M:%SZ') AS first_departure,
      strftime(max(arrival_time), '%Y-%m-%dT%H:%M:%SZ') AS last_arrival
    FROM '{parquet}'
    """
    return json.loads(subprocess.run([duckdb, "-json", "-c", sql], check=True, capture_output=True, text=True).stdout)[0]


ap = argparse.ArgumentParser()
ap.add_argument("dir")
ap.add_argument("--refresh", action="store_true")
ap.add_argument("--day")
ap.add_argument("--repo")
ap.add_argument("--release")
ap.add_argument("--ref")
ap.add_argument("--commit")
ap.add_argument("--seconds", type=int)
ap.add_argument("--duckdb", default="duckdb")
args = ap.parse_args()

parquet = f"{args.dir}/flights.parquet"
now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
if args.refresh:
    meta = json.load(open(f"{args.dir}/meta.json"))
    meta["stitched_at"] = now
else:
    partial = args.release.endswith("-mlatonly-0")
    meta = {
        "date": args.day,
        "license": LICENSE,
        "source": {
            "repo": args.repo,
            "release": args.release,
            "partial": partial,
            "note": "MLAT-only release: only aircraft located by multilateration" if partial else None,
            "parts": json.load(open(f"{args.dir}/parts.json")),
        },
        "build": {
            "commit": args.commit,
            "built_at": now,
            "seconds": args.seconds,
            "reference_sha256": {name: sha256(f"{args.ref}/{name}") for name in ("airports.csv", "airlines.csv", "routes.csv")},
        },
    }
s = stats(parquet, args.duckdb)
meta["stats"] = s
meta["flights_sha256"] = sha256(parquet)
if s["flights"] < BROKEN_FLIGHTS:
    print(f"refusing: {s}", file=sys.stderr)
    sys.exit(1)
thin = s["flights"] < MIN_FLIGHTS or (s["with_callsign"] or 0) < MIN_CALLSIGN_SHARE
if not args.refresh and thin and not meta["source"]["partial"]:
    meta["source"]["partial"] = True
    meta["source"]["note"] = (
        f"Thin release: {s['flights']:,} flights, {s['with_callsign'] or 0:.0%} with a callsign; "
        "adsb.lol's archive for this day is incomplete"
    )
json.dump(meta, open(f"{args.dir}/meta.json", "w"), indent=1)
print(json.dumps(s))
