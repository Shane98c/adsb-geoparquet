-- Example queries. Run with: duckdb -f examples/queries.sql
-- Each day is one file; read one by URL, or many with a list or a local glob.
INSTALL spatial; LOAD spatial;
SET TimeZone = 'UTC';
CREATE OR REPLACE MACRO day_url(d) AS
  'https://github.com/Shane98c/adsb-geoparquet/releases/download/v' || d || '/flights.parquet';

-- 1. A flight by its number on a day.
SELECT flight_number, callsign, registration, type_code,
       departure_airport_iata AS dep, arrival_airport_iata AS arr,
       departure_time, arrival_time, cruise_alt_ft
FROM read_parquet(day_url('2026-11-22'))
WHERE flight_number = 'UA1';

-- 2. Every flight between two airports that was in the air at a moment.
SELECT flight_number, callsign, departure_time, arrival_time
FROM read_parquet(day_url('2026-11-22'))
WHERE departure_airport_iata = 'JFK' AND arrival_airport_iata = 'LAX'
  AND TIMESTAMPTZ '2026-11-22 18:00:00+00' BETWEEN departure_time AND arrival_time
ORDER BY departure_time;

-- 3. Flights in the air between 15:00 and 16:00 UTC whose path passed within
--    about 10 km of Grand Canyon Village. The bbox test skips most rows before
--    the distance test on the simplified line (in degrees: ~0.09° ≈ 10 km).
SELECT flight_number, callsign, type_code, departure_airport_iata AS dep, arrival_airport_iata AS arr
FROM read_parquet(day_url('2026-11-22'))
WHERE bbox.xmin <= -112.14 + 0.15 AND bbox.xmax >= -112.14 - 0.15
  AND bbox.ymin <= 36.05 + 0.1 AND bbox.ymax >= 36.05 - 0.1
  AND departure_time < TIMESTAMPTZ '2026-11-22 16:00:00+00'
  AND arrival_time > TIMESTAMPTZ '2026-11-22 15:00:00+00'
  AND ST_DWithin(geometry, ST_Point(-112.14, 36.05), 0.09);

-- 4. The day's busiest airport pairs.
SELECT departure_airport_iata AS dep, arrival_airport_iata AS arr, count(*) AS flights
FROM read_parquet(day_url('2026-11-22'))
WHERE departure_airport_iata IS NOT NULL AND arrival_airport_iata IS NOT NULL
  AND departure_airport <> arrival_airport
GROUP BY ALL ORDER BY flights DESC LIMIT 10;

-- 5. Emergency squawks seen that day.
SELECT callsign, registration, type_code, emergency_codes, departure_airport, arrival_airport, departure_time
FROM read_parquet(day_url('2026-11-22'))
WHERE emergency;

-- 6. Where a flight was at a moment: interpolate along its simplified line.
--    line_times holds the Unix time of every vertex, through the line's parts
--    in order (a flight across ±180° is a MultiLineString); line_unseen marks
--    segments that cross a coverage gap, where its position isn't known.
WITH f AS (
  SELECT ST_Dump(ST_Points(geometry)) AS pts, line_times, line_unseen
  FROM read_parquet(day_url('2026-11-22')) WHERE flight_number = 'AA171'
), seg AS (
  SELECT pts[i].geom AS a, pts[i + 1].geom AS b, line_times[i] AS ta, line_times[i + 1] AS tb, line_unseen[i] AS unseen
  FROM f, range(1, len(pts)) r(i)
)
SELECT CASE WHEN unseen THEN NULL ELSE ST_Y(a) + (ST_Y(b) - ST_Y(a)) * (t - ta) / (tb - ta) END AS lat,
       CASE WHEN unseen THEN NULL ELSE ST_X(a) + (ST_X(b) - ST_X(a)) * (t - ta) / (tb - ta) END AS lon,
       unseen
FROM seg, (SELECT epoch(TIMESTAMPTZ '2026-11-22 14:00:00+00')::BIGINT AS t)
WHERE t >= ta AND t < tb;
