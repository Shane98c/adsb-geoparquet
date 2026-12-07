# adsb-geoparquet

Every flight in [adsb.lol](https://adsb.lol)'s open ADS-B archive, one row per
flight, as daily GeoParquet. A day is about 140,000 flights worldwide in a ~60 MB file.

Each row says:
- **who flew it:** aircraft, registration, type, operator;
- **what it called itself:** callsign, airline, flight number, scheduled route;
- **where and when it took off and landed:** as far as receivers saw;
- **how it flew:** altitudes, speeds, coverage, emergencies;
- **its path:** as a simplified line with the time at every point;
- **where its full-resolution trace sits** in adsb.lol's own archive, so one HTTP range request fetches every position.

adsb.lol publishes the whole sky every day as a raw tarball (3–4 GB). That's
complete, but there is no way to ask it "UA1 on 22 November" or "what flew
over the Grand Canyon at 3 pm" without reading all of it. This dataset is that
missing index. It's built daily from adsb.lol's release and backfilled to the
start of their archive in February 2023.

## Get it

Each day is a release, `vYYYY-MM-DD`, holding two files:
- `flights.parquet`, the table;
- `meta.json`, its source release, archive parts and stats.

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

For many days, download the files and read them as one table:

```sql
SELECT * FROM read_parquet('flights/*/flights.parquet', hive_partitioning = true)
```

That needs a `flights/date=YYYY-MM-DD/flights.parquet` layout. A date filter then only opens the matching files.

GitHub's release downloads don't send CORS headers, so a browser page can't
read these files directly. Use a server or a mirror for that.

## What's a flight

One airborne stretch of one aircraft. A new flight starts:
- where readsb marks a new leg;
- where the aircraft leaves the ground;
- after a gap of over 15 minutes, if it was low at both ends or made too little ground to have kept flying. That is a landing no receiver saw, while an ocean crossing out of coverage stays one flight.

Stretches under two minutes are dropped.

Departure and arrival airports are the nearest
[OurAirports](https://ourairports.com/data/) airport to where the flight was
seen leaving or reaching the ground, within 6 km, or to its first or last
point if that was below 5,000 ft, within 25 km. `departure_seen` and
`arrival_seen` say which (`ground`, `low`, `none`).

Two fills cover ends nobody saw:
- **Midnight.** A flight that 00:00 UTC cuts in two is one row in each day's file, flagged `starts_at_day_edge` or `ends_at_day_edge`. Once both days are built, each half takes the other's airport and links to it (`continues_from`, `continues_to`).
- **Schedule.** Where one end was seen and the callsign's scheduled route (VRS standing data) has it, the other end comes from the schedule, `seen = 'scheduled'`. This only happens when the track was heading toward that airport, or came from it.

A flight seen first or last high up for any other reason, usually outside coverage, has no airport there.

## Columns

| column | type | meaning |
|---|---|---|
| `flight_id` | string | `hex-departureunixtime`, stable across rebuilds of the same day |
| `date` | date | the archive day (UTC) |
| `hex` | string | ICAO 24-bit address, lowercase; `~` prefix for non-ICAO (TIS-B) addresses |
| `non_icao` | bool | address is not an ICAO one |
| `registration`, `type_code`, `type_description`, `owner_operator`, `year_built` | | from readsb's aircraft database |
| `category` | string | ADS-B emitter category (A1 light … A5 heavy, A7 rotorcraft, …) |
| `db_flags` | int | readsb database flags; also split out as: |
| `military`, `interesting`, `pia`, `ladd` | bool | military; "interesting"; Privacy ICAO Address; on the FAA's Limiting Aircraft Data Displayed list |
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
| `starts_at_day_edge`, `ends_at_day_edge` | bool | the flight runs on past 00:00 UTC into the neighbouring day |
| `continues_from`, `continues_to` | string | the `flight_id` of the same flight's other half in the neighbouring day's file |
| `path_km`, `great_circle_km` | float | distance flown along the trace; first to last point |
| `max_alt_ft`, `max_alt_geom_ft`, `cruise_alt_ft` | int | highest barometric and GNSS altitude; 90th-percentile barometric |
| `max_gs_kt`, `cruise_gs_kt`, `max_mach` | float | ground speed (max; median near cruise altitude), Mach |
| `points`, `max_gap_s`, `coverage` | | trace points; longest gap between airborne points; share of airborne minutes with a point |
| `sources`, `mlat_share` | map, float | points by source (`adsb_icao`, `mlat`, `tisb_*`, …); share from MLAT |
| `adsb_version`, `min_nic`, `min_nac_p` | int | ADS-B version, and the lowest integrity/accuracy categories seen |
| `bbox` | struct | `{xmin, ymin, xmax, ymax}` of the airborne points |
| `crosses_antimeridian` | bool | the path crosses ±180°; its geometry is then a MultiLineString split there, and its bbox spans all longitudes |
| `geometry` | LineString / MultiLineString (WKB, OGC:CRS84) | the airborne path, simplified to within 0.5 km |
| `line_times`, `line_alt_ft` | int[] | Unix time and barometric altitude at each vertex of `geometry`, through its parts in order |
| `archive_release`, `archive_part`, `trace_offset`, `trace_size`, `trace_spans_parts` | | where the aircraft's full trace for the day sits in adsb.lol's release: the tarball part, the byte offset in it, and its gzipped size (it continues into the next part when `trace_spans_parts`) |
| `leg_index`, `legs_that_day` | int | this flight's place among the aircraft's flights that day |

Rows are sorted by `departure_time`, so time filters skip most row groups.

## Coverage and caveats

- **Receivers.** Coverage is adsb.lol's volunteer receivers: dense over North America, Europe and parts of Asia, thin over oceans, Africa, Siberia and remote land. Flights there are cut short, merged or missing.
- **Airports and numbers.** Airports and flight numbers are inferred and will sometimes be wrong or missing.
- **Scheduled routes.** `scheduled_route` is today's schedule for that callsign, which may differ from the day's.
- **Start date.** The archive starts on 16 February 2023 (early days were adsb.lol's test releases), and coverage grew through 2023.
- **Privacy.** This dataset republishes what adsb.lol publishes: it includes every aircraft, including those on the FAA's LADD list or using Privacy ICAO Addresses, flagged by `ladd` and `pia`. Filter on those columns if your use should respect them.

## Build it yourself

`pipeline/build_day.sh 2026-11-22 out/` streams the day's release through
`pipeline/index_day.py` (standard-library Python) into
`pipeline/to_parquet.sql` (DuckDB with the spatial extension), then checks the
result (`pipeline/check_day.py`). It takes about 5 minutes and needs no more
disk than the output. [`.github/workflows/build.yml`](.github/workflows/build.yml)
runs it daily and for backfills.

## Licence and credits

- **Data:** [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/). It is a derivative of the adsb.lol archive, so © adsb.lol contributors. If you publish a database made from it, share it alike and credit adsb.lol.
- **Airline names and scheduled routes:** [VRS standing data](https://github.com/vradarserver/standing-data) (CC0).
- **Airports:** [OurAirports](https://ourairports.com/data/) (public domain).
- **Code:** Apache-2.0.

Related work:
- [OpenSky Network](https://opensky-network.org)'s flights tables, for research access;
- [jcolot/adsb-lol-globe-catmull-rom](https://github.com/jcolot/adsb-lol-globe-catmull-rom), smoothed per-airport legs for a 3-D viewer;
- [world-flights](https://github.com/AlreadyOpen/world-flights), every point as GeoParquet.

Maintained by [Flyover Country](https://flyovercountry.app).
