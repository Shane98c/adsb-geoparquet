"""One day of adsb.lol's globe_history archive, read as its tar stream on
stdin, as one row per flight (newline-delimited JSON on stdout), for
to_parquet.sql to write as GeoParquet.

    cat day.tar.aa day.tar.ab | python3 index_day.py --day 2026-11-22 \
        --parts parts.json --ref ref/ > flights.ndjson

A flight is one airborne stretch of one aircraft: it starts where readsb
marks a new leg, where the aircraft leaves the ground, or after a long gap
low down (a landing nobody saw), and ends at the next such point. Each row
says who flew it, what it called itself, where and when it took off and
landed (as far as receivers saw), how it flew, a simplified line of its
path, and where its full trace sits in the archive.

Standard library only, so it runs anywhere Python 3.10+ does.
"""

import argparse
import csv
import gzip
import json
import math
import sys
import tarfile
from collections import Counter

# readsb trace point: [dt, lat, lon, alt_baro (ft | "ground" | null), gs (kt),
# track, flags, vert_rate, details | null, source, alt_geom, geom_rate, ias, roll]
FLAG_NEW_LEG = 2
# dbFlags bits, from readsb's aircraft database
DB_MILITARY, DB_INTERESTING, DB_PIA, DB_LADD = 1, 2, 4, 8

LOW_FT = 5000  # an airborne point this low is near an airport
# A gap this long between airborne points is a landing nobody saw when the
# aircraft was low at both ends, or when it made less ground than this speed
# over the gap (it stood somewhere); an ocean crossing out of coverage makes far more.
GAP_S = 900
STOPPED_KMH = 280
MIN_AIRBORNE_S = 120  # shorter airborne stretches are noise
GROUND_BEFORE_S = 900  # a ground fix this close before takeoff marks where it left from
AIRPORT_KM_GROUND = 6
AIRPORT_KM_LOW = 25
DAY_EDGE_S = 300  # a flight seen this close to 00:00Z may run on into the next day's file
SIMPLIFY_KM = 0.5
EMERGENCY_SQUAWKS = {"7500", "7600", "7700"}
# ADS-B emergency status values that are emergencies; "lifeguard" (a medical
# flight's priority) is kept as a code but isn't one.
EMERGENCY_STATUS = {"general", "minfuel", "nordo", "unlawful", "downed"}
# A code counts only when this many points carry it: single-point status
# values are often bit errors.
EMERGENCY_MIN_POINTS = 3


def km_between(lat1, lon1, lat2, lon2):
    r = math.pi / 180
    a = math.sin((lat2 - lat1) * r / 2) ** 2 + math.cos(lat1 * r) * math.cos(lat2 * r) * math.sin((lon2 - lon1) * r / 2) ** 2
    return 12742 * math.asin(min(1, math.sqrt(a)))


class Airports:
    """OurAirports airports on a 1° grid, for the nearest to a point."""

    TYPES = {"large_airport", "medium_airport", "small_airport", "heliport", "seaplane_base"}
    # Taken as nearer by this many km, so a field's own airport beats the
    # strips and heliports around it.
    PULL_KM = {"large_airport": 6, "medium_airport": 3, "small_airport": 0, "heliport": -4, "seaplane_base": -4}

    def __init__(self, path):
        self.grid = {}
        self.by_code = {}
        with open(path, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if row["type"] not in self.TYPES or row["name"].startswith("(Duplicate)"):
                    continue
                lat, lon = float(row["latitude_deg"]), float(row["longitude_deg"])
                code = row["icao_code"] or row["gps_code"] or row["ident"]
                airport = (lat, lon, code, row["iata_code"] or None, row["name"], row["iso_country"] or None, row["type"], row["scheduled_service"] == "yes")
                self.grid.setdefault((math.floor(lat), math.floor(lon)), []).append(airport)
                if row["type"] in ("large_airport", "medium_airport") or row["scheduled_service"] == "yes":
                    self.by_code.setdefault(code, airport)

    def nearest(self, lat, lon, within_km, on_ground):
        """Seen on the ground, any airport (a heliport only within 0.5 km);
        seen only low nearby, one with scheduled service or a large or medium one."""
        best = None
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for a in self.grid.get((math.floor(lat) + dy, math.floor(lon) + dx), ()):
                    if not on_ground and not (a[7] or a[6] in ("large_airport", "medium_airport")):
                        continue
                    km = km_between(lat, lon, a[0], a[1])
                    if a[6] in ("heliport", "seaplane_base") and km > 0.5:
                        continue
                    weight = km - self.PULL_KM[a[6]]
                    if km <= within_km and (best is None or weight < best[0]):
                        best = (weight, km, a)
        return best and (best[1], best[2])


def load_airlines(path):
    """VRS standing data: ICAO airline code → (IATA code, name)."""
    out = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            if row["ICAO"]:
                out[row["ICAO"]] = (row["IATA"] or None, row["Name"] or None)
    return out


def load_routes(path):
    """VRS standing data: callsign → scheduled airports (ICAO), in order."""
    out = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            if row["Callsign"] and row["AirportCodes"]:
                out[row["Callsign"]] = row["AirportCodes"].split("-")
    return out


def simplify(points, tolerance_km):
    """Douglas-Peucker on (lat, lon) in a local flat projection; keeps indices."""
    n = len(points)
    if n <= 2:
        return list(range(n))
    lat0 = points[n // 2][0]
    kx = 111.32 * math.cos(math.radians(lat0))
    xy = [((p[1] - points[0][1] + 540) % 360 - 180, p[0]) for p in points]
    xy = [(x * kx, y * 110.57) for x, y in xy]
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        i, j = stack.pop()
        ax, ay = xy[i]
        bx, by = xy[j]
        dx, dy = bx - ax, by - ay
        length = math.hypot(dx, dy)
        far, at = -1.0, -1
        for k in range(i + 1, j):
            px, py = xy[k]
            d = abs(dy * (px - ax) - dx * (py - ay)) / length if length > 1e-9 else math.hypot(px - ax, py - ay)
            if d > far:
                far, at = d, k
        if far > tolerance_km:
            keep[at] = True
            stack.append((i, at))
            stack.append((at, j))
    return [k for k in range(n) if keep[k]]


def split_antimeridian(vertices):
    """(t, lat, lon, alt) vertices → line parts split where they cross ±180°,
    with the times and altitudes of every vertex of every part in order (a
    crossing adds one vertex at each edge, at the interpolated time)."""
    parts, times, alts = [[]], [], []
    for k, (t, lat, lon, alt) in enumerate(vertices):
        if k:
            pt, plat, plon, palt = vertices[k - 1]
            if abs(lon - plon) > 180:
                edge = 180 if plon > 0 else -180
                span = (lon + (360 if plon > 0 else -360)) - plon
                f = (edge - plon) / span if span else 0
                clat = plat + (lat - plat) * f
                ct = int(pt + (t - pt) * f)
                calt = int(palt + (alt - palt) * f)
                parts[-1].append((clat, edge))
                parts.append([(clat, -edge)])
                times += [ct, ct]
                alts += [calt, calt]
        parts[-1].append((lat, lon))
        times.append(int(t))
        alts.append(int(alt))
    return parts, times, alts


def wkt(parts):
    def ring(part):
        return "(" + ",".join(f"{lon:.5f} {lat:.5f}" for lat, lon in part) + ")"

    if len(parts) == 1:
        return "LINESTRING" + ring(parts[0])
    return "MULTILINESTRING(" + ",".join(ring(p) for p in parts) + ")"


def percentile(values, q):
    if not values:
        return None
    s = sorted(values)
    return s[min(len(s) - 1, int(q * (len(s) - 1) + 0.5))]


class Day:
    def __init__(self, day, parts, airports, airlines, routes):
        self.day = day
        self.parts = parts
        self.airports = airports
        self.airlines = airlines
        self.routes = routes
        y, m, d = map(int, day.split("-"))
        import calendar

        self.start = calendar.timegm((y, m, d, 0, 0, 0))

    def locate(self, offset, size):
        """The part a trace's bytes sit in, and its offset there."""
        base = 0
        for part in self.parts:
            if offset < base + part["size"]:
                return part["name"], offset - base, offset + size > base + part["size"]
            base += part["size"]
        return None, None, None

    def flights(self, data, offset, size):
        base = data.get("timestamp", 0)
        hex_ = str(data.get("icao", "")).lower()
        trace = data.get("trace") or []
        legs = []
        leg = None
        last_ground = None
        for p in trace:
            if len(p) < 4 or p[1] is None:
                continue
            t = base + p[0]
            alt = p[3]
            flags = p[6] if len(p) > 6 and isinstance(p[6], int) else 0
            if alt == "ground":
                if leg:
                    leg["landed"] = (t, p[1], p[2])
                    legs.append(leg)
                    leg = None
                last_ground = (t, p[1], p[2])
                continue
            airborne = isinstance(alt, (int, float))
            if leg and (flags & FLAG_NEW_LEG or (airborne and self.stopped(leg, t, p))):
                legs.append(leg)
                leg = None
                last_ground = None
            if not airborne:
                if leg:
                    leg["points"].append((t, p))
                continue
            if not leg:
                ground = last_ground if last_ground and t - last_ground[0] <= GROUND_BEFORE_S else None
                leg = {"points": [], "left": ground, "landed": None, "last_alt": alt}
            leg["points"].append((t, p))
            leg["last_alt"] = alt
        if leg:
            legs.append(leg)
        legs = [l for l in legs if l["points"] and l["points"][-1][0] - l["points"][0][0] >= MIN_AIRBORNE_S]
        part, part_offset, spans = self.locate(offset, size)
        for n, l in enumerate(legs):
            row = self.row(data, hex_, l)
            row.update(
                leg_index=n,
                legs_that_day=len(legs),
                archive_part=part,
                trace_offset=part_offset,
                trace_size=size,
                trace_spans_parts=spans,
            )
            yield row

    @staticmethod
    def stopped(leg, t, p):
        """Whether the gap before this airborne point hid a landing."""
        lt, lp = leg["points"][-1]
        gap = t - lt
        if gap <= GAP_S:
            return False
        if p[3] < LOW_FT and leg["last_alt"] < LOW_FT:
            return True
        return km_between(lp[1], lp[2], p[1], p[2]) / (gap / 3600) < STOPPED_KMH

    def from_schedule(self, route, dep, arr, first, last):
        """The unseen end of a flight from its callsign's scheduled route,
        where the seen end is on that route and the track made toward (or
        came from) the scheduled airport rather than away from it."""
        seen = dep or arr
        if seen[2] not in route:
            return None
        i = route.index(seen[2])
        j = i + 1 if dep else i - 1
        if not 0 <= j < len(route):
            return None
        other = self.airports.by_code.get(route[j])
        if not other:
            return None
        far, near = (first, last) if dep else (last, first)
        to_other = km_between(near[1], near[2], other[0], other[1])
        if to_other >= km_between(far[1], far[2], other[0], other[1]) or to_other > km_between(seen[0], seen[1], other[0], other[1]):
            return None
        return other

    def end_airport(self, point, alt_ft, on_ground):
        if point is None:
            return None, None, "none"
        near = self.airports.nearest(point[1], point[2], AIRPORT_KM_GROUND if on_ground else AIRPORT_KM_LOW, on_ground)
        source = "ground" if on_ground else "low" if alt_ft is not None and alt_ft < LOW_FT else "none"
        if source == "none" or not near:
            return None, None, source
        return near[1], round(near[0], 2), source

    def row(self, data, hex_, leg):
        pts = leg["points"]
        air = [(t, p) for t, p in pts if isinstance(p[3], (int, float))]
        first_t, first = air[0]
        last_t, last = air[-1]
        callsigns, squawks, categories, sources, versions = [], [], Counter(), Counter(), Counter()
        seen_calls = Counter()
        code_points = Counter()
        nic, nac_p = [], []
        geom_alts, gs, mach = [], [], []
        for t, p in pts:
            src = p[9] if len(p) > 9 else None
            if src:
                sources[src] += 1
            if len(p) > 10 and isinstance(p[10], (int, float)):
                geom_alts.append(p[10])
            if isinstance(p[4], (int, float)):
                gs.append(p[4])
            det = p[8] if len(p) > 8 and isinstance(p[8], dict) else None
            if not det:
                continue
            cs = (det.get("flight") or "").strip()
            if cs:
                seen_calls[cs] += 1
                if not callsigns or callsigns[-1] != cs:
                    callsigns.append(cs)
            sq = det.get("squawk")
            if sq and (not squawks or squawks[-1] != sq):
                squawks.append(sq)
            if sq in EMERGENCY_SQUAWKS:
                code_points[sq] += 1
            em = det.get("emergency")
            if em and em != "none":
                code_points[em] += 1
            if det.get("category"):
                categories[det["category"]] += 1
            if isinstance(det.get("version"), int):
                versions[det["version"]] += 1
            if isinstance(det.get("nic"), int):
                nic.append(det["nic"])
            if isinstance(det.get("nac_p"), int):
                nac_p.append(det["nac_p"])
            if isinstance(det.get("mach"), (int, float)):
                mach.append(det["mach"])
        codes = sorted(c for c, n in code_points.items() if n >= EMERGENCY_MIN_POINTS)
        callsign = seen_calls.most_common(1)[0][0] if seen_calls else None
        airline_icao = callsign[:3] if callsign and len(callsign) > 3 and callsign[:3].isalpha() and callsign[3:4].isdigit() else None
        airline = self.airlines.get(airline_icao) if airline_icao else None
        number = callsign[3:] if airline_icao else None
        baro = [p[3] for _, p in air]
        cruise = percentile(baro, 0.9)
        cruise_gs = [p[4] for _, p in air if isinstance(p[4], (int, float)) and cruise and p[3] >= 0.9 * cruise]

        left = leg["left"]
        landed = leg["landed"]
        dep_at = left if left else (first_t, first[1], first[2])
        arr_at = landed if landed else (last_t, last[1], last[2])
        dep, dep_km, dep_src = self.end_airport(dep_at, None if left else first[3], left is not None)
        arr, arr_km, arr_src = self.end_airport(arr_at, None if landed else last[3], landed is not None)
        route = self.routes.get(callsign) if callsign else None
        if route and (dep is None) != (arr is None):
            filled = self.from_schedule(route, dep, arr, first, last)
            if filled and dep is None:
                dep, dep_km, dep_src = filled, round(km_between(first[1], first[2], filled[0], filled[1]), 2), "scheduled"
            elif filled:
                arr, arr_km, arr_src = filled, round(km_between(last[1], last[2], filled[0], filled[1]), 2), "scheduled"

        path_km = 0.0
        max_gap = 0
        for (ta, a), (tb, b) in zip(air, air[1:]):
            path_km += km_between(a[1], a[2], b[1], b[2])
            max_gap = max(max_gap, tb - ta)
        minutes = {int(t // 60) for t, _ in air}
        span_min = int(last_t // 60) - int(first_t // 60) + 1

        latlon = [(p[1], p[2]) for _, p in air]
        keep = simplify(latlon, SIMPLIFY_KM)
        parts, times, alts = split_antimeridian([(air[k][0], air[k][1][1], air[k][1][2], air[k][1][3]) for k in keep])
        lats = [p[1] for _, p in air]
        lons = [p[2] for _, p in air]
        db = int(data.get("dbFlags") or 0)
        year = data.get("year")
        flight_number = f"{airline[0]}{number}" if airline and airline[0] and number else None

        return {
            "flight_id": f"{hex_}-{int(first_t)}",
            "date": self.day,
            "hex": hex_,
            "non_icao": hex_.startswith("~"),
            "registration": data.get("r"),
            "type_code": data.get("t"),
            "type_description": data.get("desc"),
            "owner_operator": data.get("ownOp"),
            "year_built": int(year) if isinstance(year, str) and year.isdigit() else None,
            "category": categories.most_common(1)[0][0] if categories else None,
            "db_flags": db,
            "military": bool(db & DB_MILITARY),
            "interesting": bool(db & DB_INTERESTING),
            "pia": bool(db & DB_PIA),
            "ladd": bool(db & DB_LADD),
            "callsign": callsign,
            "callsigns": callsigns,
            "airline_icao": airline_icao if airline else None,
            "airline_iata": airline[0] if airline else None,
            "airline_name": airline[1] if airline else None,
            "flight_number": flight_number,
            "scheduled_route": route,
            "squawks": squawks,
            "emergency": any(c in EMERGENCY_SQUAWKS or c in EMERGENCY_STATUS for c in codes),
            "emergency_codes": codes,
            "first_seen": int(pts[0][0] if not left else left[0]),
            "last_seen": int(arr_at[0]),
            "departure_time": int(first_t),
            "arrival_time": int(last_t),
            "duration_s": int(last_t - first_t),
            "departure_lat": round(first[1], 5),
            "departure_lon": round(first[2], 5),
            "arrival_lat": round(last[1], 5),
            "arrival_lon": round(last[2], 5),
            "departure_airport": dep[2] if dep else None,
            "departure_airport_iata": dep[3] if dep else None,
            "departure_airport_name": dep[4] if dep else None,
            "departure_country": dep[5] if dep else None,
            "departure_airport_km": dep_km,
            "departure_seen": dep_src,
            "arrival_airport": arr[2] if arr else None,
            "arrival_airport_iata": arr[3] if arr else None,
            "arrival_airport_name": arr[4] if arr else None,
            "arrival_country": arr[5] if arr else None,
            "arrival_airport_km": arr_km,
            "arrival_seen": arr_src,
            "starts_at_day_edge": left is None and first_t - self.start < DAY_EDGE_S,
            "ends_at_day_edge": landed is None and self.start + 86400 - last_t < DAY_EDGE_S,
            "path_km": round(path_km, 1),
            "great_circle_km": round(km_between(first[1], first[2], last[1], last[2]), 1),
            "max_alt_ft": max(baro),
            "max_alt_geom_ft": max(geom_alts) if geom_alts else None,
            "cruise_alt_ft": cruise,
            "max_gs_kt": round(max(gs), 1) if gs else None,
            "cruise_gs_kt": round(percentile(cruise_gs, 0.5), 1) if cruise_gs else None,
            "max_mach": round(max(mach), 3) if mach else None,
            "points": len(pts),
            "max_gap_s": int(max_gap),
            "coverage": round(len(minutes) / span_min, 3) if span_min else None,
            "sources": dict(sources),
            "mlat_share": round(sources.get("mlat", 0) / max(1, sum(sources.values())), 3),
            "adsb_version": versions.most_common(1)[0][0] if versions else None,
            "min_nic": min(nic) if nic else None,
            "min_nac_p": min(nac_p) if nac_p else None,
            "min_lat": round(min(lats), 5),
            "min_lon": round(min(lons), 5),
            "max_lat": round(max(lats), 5),
            "max_lon": round(max(lons), 5),
            "crosses_antimeridian": len(parts) > 1,
            "line_wkt": wkt(parts),
            "line_times": times,
            "line_alt_ft": alts,
        }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", required=True)
    ap.add_argument("--parts", required=True, help="JSON list of the archive's parts: [{name, size}]")
    ap.add_argument("--ref", required=True, help="folder with airports.csv, airlines.csv, routes.csv")
    args = ap.parse_args()
    parts = json.load(open(args.parts))
    day = Day(
        args.day,
        parts,
        Airports(f"{args.ref}/airports.csv"),
        load_airlines(f"{args.ref}/airlines.csv"),
        load_routes(f"{args.ref}/routes.csv"),
    )
    out = sys.stdout
    aircraft = flights = 0
    with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as tar:
        for m in tar:
            if not m.isfile() or "trace_full" not in m.name:
                continue
            raw = tar.extractfile(m).read()
            try:
                data = json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)
            except (OSError, ValueError):
                continue
            aircraft += 1
            for row in day.flights(data, m.offset_data, m.size):
                out.write(json.dumps(row, separators=(",", ":")) + "\n")
                flights += 1
            if aircraft % 10000 == 0:
                print(f"{aircraft} aircraft, {flights} flights", file=sys.stderr, flush=True)
    print(f"done: {aircraft} aircraft, {flights} flights", file=sys.stderr, flush=True)


if __name__ == "__main__":
    main()
