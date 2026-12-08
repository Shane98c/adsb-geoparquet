-- flights.ndjson (from index_day.py) → flights.parquet (GeoParquet 1.0), sorted
-- by departure time so time filters skip most row groups.
-- Run as: duckdb -c "SET VARIABLE src = '...'; SET VARIABLE dst = '...';" -f to_parquet.sql
INSTALL spatial;
LOAD spatial;
SET TimeZone = 'UTC';
COPY (
  SELECT
    flight_id, date::DATE AS date, hex, non_icao, registration, type_code, type_description,
    owner_operator, year_built, category, db_flags, military, interesting, pia, ladd,
    callsign, callsigns, airline_icao, airline_iata, airline_name, flight_number, scheduled_route,
    squawks, emergency, emergency_codes,
    to_timestamp(first_seen) AS first_seen,
    to_timestamp(last_seen) AS last_seen,
    to_timestamp(departure_time) AS departure_time,
    to_timestamp(arrival_time) AS arrival_time,
    duration_s,
    departure_lat, departure_lon, arrival_lat, arrival_lon,
    departure_airport, departure_airport_iata, departure_airport_name, departure_country, departure_airport_km, departure_seen,
    arrival_airport, arrival_airport_iata, arrival_airport_name, arrival_country, arrival_airport_km, arrival_seen,
    start_reason, end_reason, starts_at_day_edge, ends_at_day_edge,
    NULL::VARCHAR AS continues_from, NULL::VARCHAR AS continues_to, departure_own, arrival_own,
    path_km, great_circle_km, max_alt_ft, max_alt_geom_ft, cruise_alt_ft, max_gs_kt, cruise_gs_kt, max_mach,
    points, max_gap_s, coverage, sources, mlat_share, adsb_version, min_nic, min_nac_p,
    {'xmin': min_lon, 'ymin': min_lat, 'xmax': max_lon, 'ymax': max_lat} AS bbox, crosses_antimeridian,
    ST_GeomFromText(line_wkt) AS geometry,
    line_times, line_alt_ft, line_unseen,
    getvariable('release') AS archive_release, archive_part, trace_offset, trace_size, trace_spans_parts,
    leg_index, legs_that_day
  FROM read_json(getvariable('src'), format = 'newline_delimited', columns = {
    flight_id: 'VARCHAR', date: 'VARCHAR', hex: 'VARCHAR', non_icao: 'BOOLEAN', registration: 'VARCHAR',
    type_code: 'VARCHAR', type_description: 'VARCHAR', owner_operator: 'VARCHAR', year_built: 'SMALLINT',
    category: 'VARCHAR', db_flags: 'SMALLINT', military: 'BOOLEAN', interesting: 'BOOLEAN', pia: 'BOOLEAN',
    ladd: 'BOOLEAN', callsign: 'VARCHAR', callsigns: 'VARCHAR[]', airline_icao: 'VARCHAR',
    airline_iata: 'VARCHAR', airline_name: 'VARCHAR', flight_number: 'VARCHAR', scheduled_route: 'VARCHAR[]',
    squawks: 'VARCHAR[]', emergency: 'BOOLEAN', emergency_codes: 'VARCHAR[]',
    first_seen: 'BIGINT', last_seen: 'BIGINT', departure_time: 'BIGINT', arrival_time: 'BIGINT',
    duration_s: 'INTEGER', departure_lat: 'DOUBLE', departure_lon: 'DOUBLE', arrival_lat: 'DOUBLE',
    arrival_lon: 'DOUBLE', departure_airport: 'VARCHAR', departure_airport_iata: 'VARCHAR',
    departure_airport_name: 'VARCHAR', departure_country: 'VARCHAR', departure_airport_km: 'FLOAT',
    departure_seen: 'VARCHAR', arrival_airport: 'VARCHAR', arrival_airport_iata: 'VARCHAR',
    arrival_airport_name: 'VARCHAR', arrival_country: 'VARCHAR', arrival_airport_km: 'FLOAT',
    arrival_seen: 'VARCHAR', start_reason: 'VARCHAR', end_reason: 'VARCHAR',
    starts_at_day_edge: 'BOOLEAN', ends_at_day_edge: 'BOOLEAN',
    departure_own: 'STRUCT(airport VARCHAR, iata VARCHAR, name VARCHAR, country VARCHAR, km FLOAT, seen VARCHAR)',
    arrival_own: 'STRUCT(airport VARCHAR, iata VARCHAR, name VARCHAR, country VARCHAR, km FLOAT, seen VARCHAR)',
    path_km: 'FLOAT', great_circle_km: 'FLOAT', max_alt_ft: 'INTEGER', max_alt_geom_ft: 'INTEGER',
    cruise_alt_ft: 'INTEGER', max_gs_kt: 'FLOAT', cruise_gs_kt: 'FLOAT', max_mach: 'FLOAT',
    points: 'INTEGER', max_gap_s: 'INTEGER', coverage: 'FLOAT', sources: 'MAP(VARCHAR, INTEGER)',
    mlat_share: 'FLOAT', adsb_version: 'TINYINT', min_nic: 'TINYINT', min_nac_p: 'TINYINT',
    min_lat: 'DOUBLE', min_lon: 'DOUBLE', max_lat: 'DOUBLE', max_lon: 'DOUBLE', crosses_antimeridian: 'BOOLEAN', line_wkt: 'VARCHAR',
    line_times: 'BIGINT[]', line_alt_ft: 'INTEGER[]', line_unseen: 'BOOLEAN[]', archive_part: 'VARCHAR', trace_offset: 'BIGINT',
    trace_size: 'INTEGER', trace_spans_parts: 'BOOLEAN', leg_index: 'SMALLINT', legs_that_day: 'SMALLINT'
  })
  ORDER BY departure_time, hex
) TO (getvariable('dst')) (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 20000, KV_METADATA {
  license: 'ODbL-1.0 https://opendatacommons.org/licenses/odbl/1-0/',
  attribution: 'Derived from the adsb.lol globe_history archive (https://github.com/adsblol), (c) adsb.lol contributors. Airlines and routes: VRS standing data (CC0). Airports: OurAirports (public domain).',
  source: 'https://github.com/Shane98c/adsb-geoparquet'
});
