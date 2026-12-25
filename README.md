# adsb-geoparquet

Every flight in [adsb.lol](https://adsb.lol)'s open ADS-B archive, one row per
flight (one aircraft's stretch from takeoff to landing, as far as receivers
saw it), as daily GeoParquet. A day is about 150,000 flights worldwide in a ~60 MB file.

Each row has:
- the aircraft: ICAO address, registration, type and operator;
- its callsign, airline, flight number and scheduled route;
- where and when it took off and landed, as far as receivers saw;
- altitudes, speeds, coverage and emergency codes;
- its path as a simplified line, with the time at every vertex;
- where to find every recorded position: the byte range of the aircraft's trace in adsb.lol's archive, which one HTTP range request fetches (two when it straddles two of the archive's 2 GB parts).

adsb.lol publishes every aircraft it tracked each day as one tarball of 3–4 GB.
To answer "UA1 on 22 November" or "what flew over the Grand Canyon at 3 pm"
from it, you have to read the whole tarball. This dataset indexes it by flight.
It's built daily from adsb.lol's release and backfilled to the start of their
archive in February 2023.

## Get it

Each day is a release, `vYYYY-MM-DD`, holding two files:
- `flights.parquet`, the table;
- `meta.json`: the licence, the adsb.lol release it was built from and that release's parts, the pipeline commit and the hashes of the airport, airline and route tables used, the file's SHA-256, and summary stats.

[`manifest.json`](https://github.com/Shane98c/adsb-geoparquet/releases/download/manifest/manifest.json)
lists every day and its URLs.

```sql
-- duckdb
INSTALL spatial; LOAD spatial;
SELECT flight_number, departure_airport_iata, arrival_airport_iata, departure_time, arrival_time
FROM 'https://github.com/Shane98c/adsb-geoparquet/releases/download/v2026-11-22/flights.parquet'
WHERE flight_number = 'UA1';
```

[`examples/queries.sql`](examples/queries.sql) has more, including:
- flights between two airports in the air at a moment;
- flights passing near a point;
- the busiest routes;
- emergencies;
- where a flight was at a given second.

[`examples/trace.py`](examples/trace.py) fetches a flight's full trace from adsb.lol's archive.

For several days, pass DuckDB a list of URLs. For many days, download them into
one folder per day and read them as one table:

```sh
gh release download v2026-11-22 -R Shane98c/adsb-geoparquet -p flights.parquet -D flights/date=2026-11-22
```

```sql
SELECT * FROM read_parquet('flights/*/flights.parquet', hive_partitioning = true)
```

The `date=…` folder names become a `date` column, and a filter on it only opens
the matching files.

The line columns (`geometry`, `line_times`, `line_alt_ft`, `line_unseen`) are about two thirds
of each file. Parquet is read by column, so a query that doesn't select them
doesn't download them, over HTTP or locally.

### From a browser

GitHub's release downloads don't send CORS headers, so a web page can't read
them. The same files are mirrored at `https://adsb.flyovercountry.app`, which
any page can read, with range requests, from DuckDB-Wasm or `fetch`:

- `https://adsb.flyovercountry.app/flights/date=2026-11-22/flights.parquet`
- `https://adsb.flyovercountry.app/flights/date=2026-11-22/meta.json`
- `https://adsb.flyovercountry.app/manifest.json`, which lists each day's
  mirror URLs under `mirror`.

The mirror uses the same `date=…` folders as the download example above.

## Splitting flights and finding airports

A flight is one airborne stretch of one aircraft. adsb.lol's archive holds one
trace per aircraft per day, written by readsb, the software that aggregates its
receivers' messages.
`start_reason` and `end_reason` say why each flight starts and ends where it does:
- `ground`: the aircraft was seen on the ground. A ground fix counts as the landing only within 15 minutes and 40 km of the last airborne point; otherwise the flight ends as `lost`.
- `new_leg_flag`: readsb flagged the point as the start of a new flight.
- `gap_low`: a gap of over 15 minutes with the aircraft below 5,000 ft at both ends, taken as a landing out of view of receivers.
- `gap_stopped`: a gap of over 15 minutes in which the aircraft covered less than half the distance its recent speed would give, while low or descending before the gap and climbing after it, so it must have been on the ground out of view. An aircraft that keeps flying out of coverage covers about that distance and stays one flight.
- `callsign_change`: a gap of over 30 minutes with one airline callsign before it and another after it, in which the aircraft covered less than half the distance its cruise speed would give. This is how an out-and-back flown beyond coverage is told apart when the aircraft was only seen at cruise.
- `day_edge`: 00:00 UTC, where the day's file ends.
- `appeared` or `lost`: coverage began or ended while the aircraft was in the air.

Airborne stretches under two minutes are dropped.

Departure and arrival airports are the nearest
[OurAirports](https://ourairports.com/data/) airport to where the flight was
seen leaving or reaching the ground, within 6 km, or to its first or last
point if that was below 5,000 ft, within 25 km. `departure_seen` and
`arrival_seen` say which (`ground`, `low`, `none`).

Two steps fill in ends that receivers didn't see: joining flights across
midnight, and filling from the schedule.

A flight that 00:00 UTC cuts in two is one row in each day's file, flagged
`starts_at_day_edge` or `ends_at_day_edge`. Once both days are built, the two
halves are joined when each is the other's nearest in time, no more than 15
minutes apart, and the aircraft's speed could have covered the distance between
them. They link to
each other (`continues_from`, `continues_to`), and for each end both halves
report whichever half saw it best: on the ground, then low, then from the
schedule. The join works from each half's own findings (`departure_own`,
`arrival_own`), so running it again gives the same result. Where an end comes
from the other half, `*_airport_km` and `*_seen` describe that half's fix.

Where one end was seen and is on the callsign's scheduled route, from Virtual
Radar Server's open standing data (VRS), the other end comes from the schedule,
with `seen = 'scheduled'`. The schedule is used only when the flight's last
position is closer to the scheduled airport than its first was (for a
departure, the reverse).

Otherwise, a flight first or last seen high up, usually because it was outside
coverage, has no airport at that end.

## Columns

| column | type | meaning |
|---|---|---|
| `flight_id` | string | `hex-departuretime`, the time in Unix seconds; stable across rebuilds of the same day |
| `date` | date | the archive day (UTC) |
| `hex` | string | ICAO 24-bit address, lowercase; `~` prefix for non-ICAO (TIS-B) addresses |
| `non_icao` | bool | address is not an ICAO one |
| `registration`, `type_code`, `type_description`, `owner_operator`, `year_built` | | from readsb's aircraft database |
| `category` | string | ADS-B emitter category (A1 light … A5 heavy, A7 rotorcraft, …) |
| `db_flags` | int | readsb's database flags, a bit field, split out in the next four columns |
| `military`, `interesting`, `pia`, `ladd` | bool | military; marked "interesting" by readsb's database; a Privacy ICAO Address; on the FAA's Limiting Aircraft Data Displayed list |
| `callsign` | string | the callsign broadcast most during the flight |
| `callsigns` | string[] | every callsign broadcast, in order |
| `airline_icao`, `airline_iata`, `airline_name` | string | airline, from the callsign's prefix ([VRS standing data](https://github.com/vradarserver/standing-data)) |
| `flight_number` | string | IATA airline + number (`UAL1` → `UA1`, `JBU1487` → `B61487`) where the airline is known |
| `scheduled_route` | string[] | the callsign's scheduled airports (ICAO), from VRS standing data **as of the build**, not as of the day |
| `squawks` | string[] | transponder codes, in order |
| `emergency` | bool | 7500/7600/7700, or an ADS-B emergency status, on at least 3 points |
| `emergency_codes` | string[] | those codes, plus `lifeguard` (medical priority) |
| `first_seen`, `last_seen` | timestamptz | first and last point, including ground |
| `departure_time`, `arrival_time` | timestamptz | first and last airborne point |
| `duration_s` | int | airborne seconds |
| `departure_lat/lon`, `arrival_lat/lon` | double | first and last airborne position |
| `departure_airport`, `…_iata`, `…_name`, `departure_country`, `departure_airport_km`, `departure_seen` | | departure airport (ICAO/ident), IATA code, name, ISO country, distance to it, and how its end was found: `ground`, `low`, `scheduled` or `none`; the same for `arrival_*` |
| `start_reason`, `end_reason` | string | where this flight was cut from the aircraft's day (see above) |
| `starts_at_day_edge`, `ends_at_day_edge` | bool | the flight runs on past 00:00 UTC into the neighbouring day |
| `continues_from`, `continues_to` | string | the `flight_id` of the same flight's other half in the neighbouring day's file |
| `departure_own`, `arrival_own` | struct | this row's own airport finding for each end (`airport, iata, name, country, km, seen`), before any midnight join |
| `path_km`, `great_circle_km` | float | distance flown along the trace; first to last point |
| `max_alt_ft`, `max_alt_geom_ft`, `cruise_alt_ft` | int | highest barometric and GNSS altitude; 90th-percentile barometric. Where readsb recorded only GNSS altitude for a point, the barometric figures use it |
| `max_gs_kt`, `cruise_gs_kt`, `max_mach` | float | ground speed (max; median near cruise altitude), Mach |
| `points`, `max_gap_s`, `coverage` | | trace points; longest gap between airborne points; share of airborne minutes with a point |
| `sources`, `mlat_share` | map, float | points by source (`adsb_icao`, `mlat`, `tisb_*`, …); share from MLAT |
| `adsb_version`, `min_nic`, `min_nac_p` | int | ADS-B version, and the lowest integrity/accuracy categories seen |
| `bbox` | struct | `{xmin, ymin, xmax, ymax}` of the airborne points and the line |
| `crosses_antimeridian` | bool | the path crosses ±180°; its geometry is then a MultiLineString split there. Its bbox, a single box, then spans all longitudes |
| `geometry` | LineString / MultiLineString (WKB, OGC:CRS84) | the airborne path, simplified to within 0.5 km |
| `line_times`, `line_alt_ft` | int[] | Unix time and altitude (barometric, or GNSS as above) at each vertex of `geometry`, through its parts in order |
| `line_unseen` | bool[] | per vertex: the segment to the next vertex crosses a coverage gap of over 5 minutes, so the aircraft's position along it is unknown. Both sides of every such gap are vertices |
| `archive_release`, `archive_part`, `trace_offset`, `trace_size`, `trace_spans_parts` | | where the aircraft's full trace for the day sits in adsb.lol's release: the tarball part, the byte offset in it, and its gzipped size (it continues into the next part when `trace_spans_parts`) |
| `leg_index`, `legs_that_day` | int | this flight's place among the aircraft's flights that day, from 0 in time order, and how many there were |

Rows are sorted by `departure_time`, in row groups of about 20,000, so a filter
on `departure_time` skips the groups outside its range.

## Coverage and caveats

- Coverage is adsb.lol's volunteer receivers: dense over North America, Europe and parts of Asia, thin over oceans, Africa, Siberia and remote land. Flights in thin areas are cut short, merged or missing.
- Airports and flight numbers are inferred and will sometimes be wrong or missing.
- `scheduled_route` is the callsign's schedule as of the build, which may differ from the schedule on the day.
- adsb.lol's archive starts on 16 February 2023, with test releases at first, and coverage grew through 2023.
- Each day is built from adsb.lol's production release, or its staging or test release where there's no production one; `meta.json` names the release. A day with only an MLAT-only release (aircraft located by multilateration, without their own position reports) is built from that, with `source.partial` set in its `meta.json`. So is a day whose release is much thinner than usual (under 5,000 flights, or under half of them with a callsign), as on 2026-05-05, or has a gap in it (a half hour with under a fifth of the day's average departures), as on 2026-12-18, when the archive stops short of midnight; `source.note` says why. Builds with fewer than 1,000 flights are refused as broken.
- The dataset includes every aircraft adsb.lol publishes, including those on the FAA's LADD list or using Privacy ICAO Addresses, flagged by `ladd` and `pia`. Filter on those columns if your use should leave them out.

## Build it yourself

You need Python 3.10 or later, the DuckDB CLI (it installs its spatial
extension on first use) and `curl`.
`pipeline/build_day.sh 2026-11-22 out/` streams the day's release through
`pipeline/index_day.py` (standard-library Python) into
`pipeline/to_parquet.sql`. Then `pipeline/meta.py` writes `meta.json`,
marking a day partial when it is thin (fewer than 5,000 flights, or under half
with a callsign) or has a gap (a half hour with under a fifth of its average
departures), and refusing a build with fewer than 1,000 flights as broken. The traces are parsed on every CPU core; a day takes about 2
minutes on a 4-core machine plus the time to download its ~4 GB archive. The
archive is downloaded one part at a time (resuming dropped connections) and
streamed into the parser, so a build needs about 3 GB of disk. Once two neighbouring days are built,
`pipeline/stitch.py A/flights.parquet B/flights.parquet`, with A the earlier
day, joins their flights across midnight.

[`.github/workflows/build.yml`](.github/workflows/build.yml) runs twice a
night, at 03:47 and 05:30 UTC, over the last 7 days, and on demand for
backfills of up to 100 days a run. adsb.lol's production upload of a day
usually ends by about 03:42 UTC, and the first run builds the day then. An
upload still under way is left alone, and until 05:00 UTC so is a day with no
production release; the 05:30 run, or the next night's, builds it. Each new day costs about 20 GitHub API
calls, about 10 of them writes, so GitHub's rate limits (1,000 calls an hour
for the workflow token, and about 500 writes an hour) hold a backfill to
roughly 45 days an hour; the scripts wait out the limits rather than fail.
Runs queue on one concurrency group, so they never publish at the
same time. A day counts as published once its release notes record the
SHA-256 of both files and GitHub's digests for the uploaded files match them;
an interrupted publish leaves the day to be built again. Every run stitches its
whole range, so rerunning a range also repairs a failed stitch. When the
repository has Cloudflare R2 credentials, each day is also copied to an R2
bucket before its GitHub release is finished.

`python3 -m unittest discover -s tests` runs the regression tests, which the
workflow runs before building.

## Related datasets

Two other open datasets are built from the same adsb.lol archive, and each is
the better choice for some uses:

- [AeroWhere Flight Tracks](https://source.coop/root-geospatial/flight-tracks)
  (Root Geospatial, ODbL): track segments over the contiguous United States,
  partitioned by map tile and day, with height above ground from USGS
  elevation data. Use it for queries over an area across many days.
- [aircraft-flight-schedules](https://github.com/MrAirspace/aircraft-flight-schedules)
  (MrAirspace, ODbL): one row per flight with origin and destination
  airports, published quarterly from 2024, with detailed airliner types. Use
  it for large aggregate studies.

This dataset adds, for each flight, a timed path, airports marked with how
they were found, flights joined across midnight, and a pointer to the full
trace, worldwide from February 2023 and updated daily.

## Licence and credits

The data is licensed under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/).
It is derived from the adsb.lol archive, © adsb.lol contributors. If you publish
a database made from it, share it under the same licence and credit adsb.lol.
The licence and attribution are also in each file's Parquet metadata and its
`meta.json`.

Airline names and scheduled routes come from [VRS standing data](https://github.com/vradarserver/standing-data)
(CC0), and airports from [OurAirports](https://ourairports.com/data/) (public
domain). The code is Apache-2.0.

Related work:
- [OpenSky Network](https://opensky-network.org)'s flights tables, for research access;
- [jcolot/adsb-lol-globe-catmull-rom](https://github.com/jcolot/adsb-lol-globe-catmull-rom), smoothed per-airport legs for a 3-D viewer;
- [world-flights](https://github.com/AlreadyOpen/world-flights), every point as GeoParquet.

Maintained by [Flyover Country](https://flyovercountry.app).
