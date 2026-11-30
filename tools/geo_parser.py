import asyncio
import heapq
import json
import math
import re
import struct
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

from .etrain_adapter import ETrainAdapter

STATIONS_FILE = Path("stations.json")
NSG_FILE = Path("dataset/station/nsg_data.json")
GEO_FILE = Path("dataset/station/stations_geo.json")
OUTLINE_FILE = Path("dataset/station/india_outline.json")
STATES_FILE = Path("dataset/station/state_borders.json")
RAIL_LINES_FILE = Path("dataset/station/rail_lines.json")

USER_AGENT = "iras-geo-parser/0.1 (python urllib)"

WIKIDATA_SPARQL = "https://query.wikidata.org/sparql"
# P5696 = Indian Railways station code, P625 = coordinate location
WIKIDATA_QUERY = """
SELECT ?item ?code ?itemLabel ?coord WHERE {
  ?item wdt:P5696 ?code .
  ?item wdt:P625 ?coord .
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}
"""
DATAMEET = "https://raw.githubusercontent.com/datameet"
DATAMEET_STATIONS_URL = f"{DATAMEET}/railways/master/stations.json"
DATAMEET_SCHEDULES_URL = f"{DATAMEET}/railways/master/schedules.json"
# Survey of India boundary incl. disputed territories, CC0
OUTLINE_URL = f"{DATAMEET}/maps/master/Country/india-composite.geojson"
STATES_SHP_URL = f"{DATAMEET}/maps/master/States/Admin2.shp"  # CC BY 4.0
STATES_DBF_URL = f"{DATAMEET}/maps/master/States/Admin2.dbf"  # state names, same order

# Stations renamed after the sources were last updated: new code -> old code
RENAMED_CODES = {
    "KLBG": "GR",  # Gulbarga -> Kalaburagi
    "VGLJ": "JHS",  # Jhansi -> Veerangana Lakshmibai Jhansi
    "NDPM": "HBD",  # Hoshangabad -> Narmadapuram
    "NITR": "ITR",  # Itwari -> Netaji Subhas Chandra Bose Itwari
    "DADN": "MHOW",  # Mhow -> Dr. Ambedkar Nagar
    "SBIB": "SBI",  # Sabarmati -> Sabarmati BG
    "MCTM": "UHP",  # Udhampur -> Martyr Captain Tushar Mahajan
    "PRRB": "ALY",  # Allahabad City -> Prayagraj Rambagh, 2 km apart in the data
    "PCOI": "COI",  # Cheoki -> Prayagraj Chheoki, wikidata still has both
    "CSMT": "CSTM",  # Mumbai CST, the nearest new code would be BB (suburban side)
}
# renames are also found automatically, see find_renames
RENAME_MAX_KM = 0.6

# words in etrain.info / datameet names spelled out for display
NAME_ABBREVIATIONS = {
    "JN": "Junction",
    "JN.": "Junction",
    "CNTL": "Central",
    "CANTT": "Cantonment",
    "CANT": "Cantonment",
    "RD": "Road",
    "HLT": "Halt",
    "H": "Halt",
    "NRTH": "North",
    "STH": "South",
    "CY": "City",
    "TERM": "Terminus",
    "NGR": "Nagar",
    "MTYR": "Martyr",
    "KSR": "KSR",
    "BG": "BG",
    "RRTS": "RRTS",
}

# State / UT names as they appear in Admin2.dbf -> vehicle registration code
STATE_CODES = {
    "Andaman & Nicobar": "AN",
    "Andhra Pradesh": "AP",
    "Arunachal Pradesh": "AR",
    "Assam": "AS",
    "Bihar": "BR",
    "Chandigarh": "CH",
    "Chhattisgarh": "CG",
    "Dadra and Nagar Haveli and Daman and Diu": "DD",
    "Delhi": "DL",
    "Goa": "GA",
    "Gujarat": "GJ",
    "Haryana": "HR",
    "Himachal Pradesh": "HP",
    "Jammu & Kashmir": "JK",
    "Jharkhand": "JH",
    "Karnataka": "KA",
    "Kerala": "KL",
    "Ladakh": "LA",
    "Lakshadweep": "LD",
    "Madhya Pradesh": "MP",
    "Maharashtra": "MH",
    "Manipur": "MN",
    "Meghalaya": "ML",
    "Mizoram": "MZ",
    "Nagaland": "NL",
    "Odisha": "OD",
    "Puducherry": "PY",
    "Punjab": "PB",
    "Rajasthan": "RJ",
    "Sikkim": "SK",
    "Tamil Nadu": "TN",
    "Telangana": "TG",
    "Tripura": "TR",
    "Uttar Pradesh": "UP",
    "Uttarakhand": "UK",
    "West Bengal": "WB",
}

# Hand fixes, for when the map shows something wrong:
# a station both sources put in the wrong place: code -> (lat, lng)
COORD_FIXES: dict[str, tuple[float, float]] = {}
# a rail line drawn between stations that aren't actually connected, as it appears
# in rail_lines.json "hops" (codes sorted, joined with "-"), e.g. "MAS-TPJ"
EXCLUDED_HOPS: set[str] = set()

OUTLINE_TOLERANCE = 0.005  # degrees, ~500 m
STATES_TOLERANCE = 0.01  # degrees, ~1 km, borders are drawn faint anyway
MIN_RING_AREA = 0.0002  # sq. degrees, ~2.5 sq. km, keeps Lakshadweep's main islands

MAX_EDGE_KM = 150  # longer "consecutive stops" are bad data or express hops
DETOUR_FACTOR = 1.35  # a hop is a chord if other stations cover it within this
# etrain.info hops only fill gaps, so they go even when the way round is longer:
# a special with few stops (04149) otherwise draws Balharshah - Nagpur straight
ETRAIN_DETOUR_FACTOR = 1.8

GAP_GROUP_KM = 25  # stations off the network this close together are one gap
MAX_ROUTES_PER_GROUP = 3  # etrain.info train routes fetched to fill one gap
MAX_ETRAIN_FAILURES = 5  # in a row, usually a captcha nobody is answering


def fetch_bytes(url: str, params: dict | None = None) -> bytes:
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/sparql-results+json"},
    )
    with urllib.request.urlopen(req, timeout=300) as res:
        return res.read()


def fetch_json(url: str, params: dict | None = None):
    return json.loads(fetch_bytes(url, params))


def clean_wikidata_label(label: str) -> str | None:
    # "Tiruchirappalli Palakkarai railway station" -> "Tiruchirappalli Palakkarai",
    # None when the item has no English label and wikidata hands back its Q-id
    if re.fullmatch(r"Q\d+", label):
        return None
    return re.sub(r"\s+(railway\s+)?station$", "", label, flags=re.IGNORECASE).strip()


def expand_name(name: str) -> str:
    # etrain.info / datameet names are upper case and abbreviated,
    # "MANGALORE CNTL" -> "Mangalore Central", for when wikidata has no label
    return " ".join(
        NAME_ABBREVIATIONS.get(word, word.capitalize()) for word in name.split()
    )


def fetch_wikidata() -> dict[str, dict]:
    print("Fetching stations from Wikidata...")
    rows = fetch_json(WIKIDATA_SPARQL, {"query": WIKIDATA_QUERY})["results"]["bindings"]
    stations = {}
    for row in rows:
        code = row["code"]["value"].strip().upper()
        match = re.match(r"Point\(([-\d.]+) ([-\d.]+)\)", row["coord"]["value"])
        if not match or code in stations:
            continue  # skip bad coordinates and duplicate items for the same code
        label = clean_wikidata_label(row["itemLabel"]["value"])
        stations[code] = {
            "name": (label or code).upper(),
            "label": label,
            "lat": float(match[2]),
            "lng": float(match[1]),
            "state": None,
        }
    print(f"Wikidata: {len(stations)} stations with coordinates")
    return stations


def fetch_datameet() -> dict[str, dict]:
    print("Fetching stations from datameet...")
    features = fetch_json(DATAMEET_STATIONS_URL)["features"]
    stations = {}
    for feature in features:
        props = feature["properties"]
        if not feature.get("geometry") or not props.get("code"):
            continue
        lng, lat = feature["geometry"]["coordinates"]
        stations[props["code"].strip().upper()] = {
            "name": props["name"].upper().strip(),
            "lat": lat,
            "lng": lng,
            "state": props.get("state"),
        }
    print(f"datameet: {len(stations)} stations with coordinates")
    return stations


def find_renames(wd: dict, dm: dict) -> dict[str, str]:
    # a code only datameet has, with a code only wikidata has at (almost) the same
    # spot, is one station renamed since datameet's data: ALD -> PRYJ
    # (Allahabad -> Prayagraj). Left alone they're two stations and split the
    # network there. Returns new code -> old code, like RENAMED_CODES
    # codes both sources still have are left alone, MAS (Chennai Central) and
    # MASS (its suburban side) are 100 m apart and are two codes on purpose
    wd_only = [code for code in wd if code not in dm]
    hand_old = set(RENAMED_CODES.values())  # the hand table already decided these
    renames = {}
    for old_code, old in dm.items():
        if old_code in wd or old_code in hand_old:
            continue
        here = (old["lng"], old["lat"])
        nearby = [
            (distance_km(here, (wd[code]["lng"], wd[code]["lat"])), code)
            for code in wd_only
            if abs(wd[code]["lat"] - old["lat"]) < 0.05
            and abs(wd[code]["lng"] - old["lng"]) < 0.05
        ]
        if nearby:
            km, new_code = min(nearby)
            if km <= RENAME_MAX_KM and new_code not in renames:
                renames[new_code] = old_code
    return renames


def build_geo(wd: dict, dm: dict, known: dict, nsg: dict) -> dict[str, dict]:
    stations = {}
    for code in wd.keys() | dm.keys():
        known_name = known.get(code, {}).get("name")
        # wikidata wins when both have it, datameet is 10-40 km off where they disagree
        if code in wd:
            loc, src = wd[code], "wikidata"
        else:
            loc, src = dm[code], "datameet"

        # name: etrain.info's, then datameet's (official style), then wikidata's
        # display_name: properly spelled and cased for the map, from wikidata
        name = known_name or dm.get(code, {}).get("name") or loc["name"]
        stations[code] = {
            "code": code,
            "name": name,
            "display_name": wd.get(code, {}).get("label") or expand_name(name),
            "lat": round(loc["lat"], 6),
            "lng": round(loc["lng"], 6),
            "nsg": nsg.get(code),
            "state": dm.get(code, {}).get("state") or loc["state"],
            "src": src,
        }

    renames = find_renames(wd, dm) | RENAMED_CODES  # the hand table wins
    print(f"Renamed stations: {len(renames)}, " + ", ".join(
        f"{old}->{new}" for new, old in sorted(renames.items())
    ))
    for new_code, old_code in renames.items():
        old = stations.pop(old_code, None)
        if not old:
            print(f"Renamed station {new_code}: old code {old_code} not found")
            continue
        if new_code in stations:
            stations[new_code]["old_code"] = old_code  # one station, the new code
            continue
        stations[new_code] = old | {
            "code": new_code,
            "name": known.get(new_code, {}).get("name", old["name"]),
            "nsg": nsg.get(new_code, old["nsg"]),
            "old_code": old_code,
        }

    for code, (lat, lng) in COORD_FIXES.items():
        if code in stations:
            stations[code] |= {"lat": lat, "lng": lng, "src": "COORD_FIXES"}
        else:
            print(f"COORD_FIXES: {code} isn't a known station, skipping")
    return stations


def simplify(points: list, tolerance: float) -> list:
    # Douglas-Peucker, iterative so long coastlines don't hit the recursion limit
    if len(points) < 3:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        start, end = stack.pop()
        (x1, y1), (x2, y2) = points[start][:2], points[end][:2]
        dx, dy = x2 - x1, y2 - y1
        norm = math.hypot(dx, dy)
        max_dist, index = 0.0, None
        for i in range(start + 1, end):
            px, py = points[i][:2]
            if norm == 0:
                dist = math.hypot(px - x1, py - y1)  # closed ring, start == end
            else:
                dist = abs(dy * px - dx * py + x2 * y1 - y2 * x1) / norm
            if dist > max_dist:
                max_dist, index = dist, i
        if index is not None and max_dist > tolerance:
            keep[index] = True
            stack += [(start, index), (index, end)]
    return [p for p, k in zip(points, keep) if k]


def ring_area(ring: list) -> float:
    # shoelace formula, sign tells the winding which we don't care about
    return abs(
        sum(
            x1 * y2 - x2 * y1
            for (x1, y1, *_), (x2, y2, *_) in zip(ring, ring[1:] + ring[:1])
        )
        / 2
    )


def clean_rings(rings: list, tolerance: float) -> list[list[list[float]]]:
    cleaned = []
    for ring in rings:
        if ring_area(ring) < MIN_RING_AREA:
            continue
        ring = simplify(ring, tolerance)
        if len(ring) >= 4:
            cleaned.append([[round(p[0], 3), round(p[1], 3)] for p in ring])
    return cleaned


def point_in_ring(x: float, y: float, ring: list) -> bool:
    # ray casting: count how many edges a ray to the right of the point crosses
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def ring_state(ring: list, states: list[dict]) -> str:
    # the state a ring sits in, tested at its middle, else the state with the
    # closest border point (tiny islands the state borders don't have)
    x = sum(p[0] for p in ring) / len(ring)
    y = sum(p[1] for p in ring) / len(ring)
    for state in states:
        if any(point_in_ring(x, y, r) for r in state["rings"]):
            return state["state"]
    nearest = min(
        states,
        key=lambda s: min(
            ((p[0] - x) ** 2 + (p[1] - y) ** 2 for r in s["rings"] for p in r),
            default=math.inf,  # states whose islands were all too small to keep
        ),
    )
    return nearest["state"]


def build_outline(geojson: dict, states: dict) -> dict:
    raw_rings = []
    for feature in geojson["features"]:
        geom = feature["geometry"]
        polygons = (
            geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
        )
        for polygon in polygons:
            raw_rings += polygon
    rings = clean_rings(raw_rings, OUTLINE_TOLERANCE)

    # name every piece of land: the mainland, and islands by the state they belong to
    mainland = max(rings, key=ring_area)
    regions = {}
    for ring in rings:
        if ring is mainland:
            name, kind = "Mainland", "mainland"
        else:
            name, kind = ring_state(ring, states["states"]), "islands"
        regions.setdefault(name, {"name": name, "kind": kind, "rings": []})
        regions[name]["rings"].append(ring)
    print(f"Outline: {len(rings)} rings, regions: {list(regions)}")

    return {
        "source": OUTLINE_URL,
        "licence": "CC0",
        "built_by": "geo_parser.py",
        "note": "Survey of India boundary incl. disputed territories, [lng, lat] rings",
        "regions": list(regions.values()),
    }


def read_shp_polygons(data: bytes) -> list[list[list[tuple]]]:
    # just enough of the ESRI shapefile format for a polygon file:
    # 100 byte header, then records of (big endian header, little endian shape)
    shapes = []
    pos = 100
    while pos < len(data):
        _, length = struct.unpack(">ii", data[pos : pos + 8])  # length in 16-bit words
        content = data[pos + 8 : pos + 8 + length * 2]
        pos += 8 + length * 2
        if struct.unpack("<i", content[:4])[0] != 5:
            shapes.append([])  # null shape, kept so rows still line up with the .dbf
            continue
        num_parts, num_points = struct.unpack("<ii", content[36:44])
        parts = struct.unpack(f"<{num_parts}i", content[44 : 44 + 4 * num_parts])
        start = 44 + 4 * num_parts
        coords = struct.unpack(
            f"<{2 * num_points}d", content[start : start + 16 * num_points]
        )
        points = list(zip(coords[0::2], coords[1::2]))
        bounds = list(parts) + [num_points]
        shapes.append([points[bounds[i] : bounds[i + 1]] for i in range(num_parts)])
    return shapes


def read_dbf_column(data: bytes, column: str) -> list[str]:
    # dBase III table that comes with a shapefile, one row per shape in the same order
    num_rows, header_len, row_len = struct.unpack("<IHH", data[4:12])
    fields = []  # (name, width)
    for pos in range(32, header_len - 1, 32):
        fields.append((data[pos : pos + 11].split(b"\0")[0].decode(), data[pos + 16]))
    values = []
    for row in range(num_rows):
        pos = header_len + row * row_len + 1  # first byte is the deleted flag
        for name, width in fields:
            if name == column:
                values.append(data[pos : pos + width].decode(errors="replace").strip())
            pos += width
    return values


def build_state_borders(shp: bytes, dbf: bytes) -> dict:
    states = []
    for name, shape in zip(read_dbf_column(dbf, "ST_NM"), read_shp_polygons(shp)):
        if name not in STATE_CODES:
            print(f"State borders: no code for {name!r}, add it to STATE_CODES")
        states.append(
            {
                "state": name,
                "code": STATE_CODES.get(name),
                "rings": clean_rings(shape, STATES_TOLERANCE),
            }
        )
    return {
        "source": STATES_SHP_URL,
        "licence": "CC BY 4.0, DataMeet India community",
        "built_by": "geo_parser.py",
        "note": "one entry per state / UT, code is the vehicle registration code, "
        "[lng, lat] rings",
        "states": states,
    }


def distance_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lng1, lat1, lng2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    )
    return 6371 * 2 * math.asin(math.sqrt(h))


def has_detour(graph: dict, coords: dict, start: str, goal: str, limit: float) -> bool:
    # A* bounded by limit km, the straight line to goal keeps the search in an ellipse
    best = {start: 0.0}
    heap = [(distance_km(coords[start], coords[goal]), 0.0, start)]
    while heap:
        _, dist, node = heapq.heappop(heap)
        if node == goal:
            return True
        if dist > best.get(node, math.inf):
            continue
        for nxt, km in graph[node].items():
            new_dist = dist + km
            if new_dist + distance_km(coords[nxt], coords[goal]) > limit:
                continue
            if new_dist < best.get(nxt, math.inf):
                best[nxt] = new_dist
                heapq.heappush(
                    heap, (new_dist + distance_km(coords[nxt], coords[goal]), new_dist, nxt)
                )
    return False


def walk_line(graph: dict, seen: set, start: str, nxt: str) -> list[str]:
    # follow a chain of stations until it hits a junction or a line end
    line = [start, nxt]
    seen.add(frozenset((start, nxt)))
    prev, cur = start, nxt
    while len(graph[cur]) == 2:
        nxt = next(n for n in graph[cur] if n != prev)
        edge = frozenset((cur, nxt))
        if edge in seen:
            break  # closed loop
        seen.add(edge)
        line.append(nxt)
        prev, cur = cur, nxt
    return line


def hop_key(a: str, b: str) -> str:
    return "-".join(sorted((a, b)))  # same format as EXCLUDED_HOPS


def datameet_routes(schedules: list) -> dict[str, list[str]]:
    # train number -> station codes in stop order
    routes = defaultdict(list)
    for stop in schedules:
        routes[stop["train_number"]].append((stop["id"], stop["station_code"]))
    return {no: [code for _, code in sorted(stops)] for no, stops in routes.items()}


def hops_from_routes(routes: dict[str, list[str]], stations: dict, src: str) -> dict:
    # every pair of consecutive stops: (code_a, code_b) sorted -> {"km", "src"}
    old_to_new = {
        stn["old_code"]: code for code, stn in stations.items() if stn.get("old_code")
    }
    coords = {code: (stn["lng"], stn["lat"]) for code, stn in stations.items()}
    hops = {}
    for train_no, codes in routes.items():
        prev = None
        for code in codes:
            code = old_to_new.get(code.upper(), code.upper())
            if code not in coords:
                continue  # can't place it, join its neighbours instead
            if prev and prev != code:
                key = tuple(sorted((prev, code)))
                if key not in hops and hop_key(*key) not in EXCLUDED_HOPS:
                    km = distance_km(coords[prev], coords[code])
                    if km <= MAX_EDGE_KM:
                        hops[key] = {"km": km, "src": src.format(train_no=train_no)}
            prev = code
    return hops


def loose_groups(stations: dict, known: dict, hops: dict) -> list[list[str]]:
    # stations worth being on a line (NSG 1-6, or etrain.info knows them) that
    # aren't, grouped with any others within GAP_GROUP_KM, biggest group first
    connected = {code for key in hops for code in key}
    loose = [
        code
        for code, stn in stations.items()
        if code not in connected and ((stn["nsg"] or 99) <= 6 or code in known)
    ]
    groups: list[list[str]] = []
    for code in loose:
        here = (stations[code]["lng"], stations[code]["lat"])
        near = [
            group
            for group in groups
            if any(
                distance_km(here, (stations[c]["lng"], stations[c]["lat"]))
                < GAP_GROUP_KM
                for c in group
            )
        ]
        for group in near:
            groups.remove(group)
        groups.append([code] + [c for group in near for c in group])
    return sorted(groups, key=len, reverse=True)


async def fill_gaps_from_etrain(
    stations: dict, known: dict, hops: dict, captcha_resolver=None
):
    # datameet's schedules are old, lines converted or opened since have no
    # trains there. ask etrain.info for current trains at each loose group and
    # add their routes, the express hop removal later keeps only what's missing
    groups = loose_groups(stations, known, hops)
    print(f"etrain.info: {len(groups)} groups of stations with no rail line")
    filled, unfilled, failures = 0, [], 0
    resolver = {"captcha_resolver": captcha_resolver} if captcha_resolver else {}
    async with ETrainAdapter(**resolver) as etrain:
        for group in groups:
            if failures >= MAX_ETRAIN_FAILURES:
                print("etrain.info: too many failures in a row (captcha?), stopping")
                unfilled += [g[0] for g in groups[groups.index(group) :]]
                break
            main = min(group, key=lambda c: (stations[c]["nsg"] or 99, c))
            try:
                trains = await etrain.trains_at(main, stations[main]["name"])
                failures = 0
            except Exception as e:
                print(f"etrain.info: trains at {main} failed: {e!r}")
                failures += 1
                unfilled.append(main)
                continue

            left = set(group)
            for train in trains[:MAX_ROUTES_PER_GROUP]:
                if not left:
                    break
                try:
                    codes = await etrain.route(train["no"], train["name"])
                except Exception as e:
                    print(f"etrain.info: route of {train['no']} failed: {e!r}")
                    continue
                new_hops = hops_from_routes(
                    {train["no"]: codes}, stations, "etrain.info {train_no}"
                )
                for key, hop in new_hops.items():
                    hops.setdefault(key, hop)  # datameet's stays if both have it
                left -= {code for key in new_hops for code in key}

            if left == set(group):
                unfilled.append(main)
            else:
                filled += 1
    print(
        f"etrain.info: filled {filled} groups, {len(unfilled)} not: {unfilled}, "
        f"{etrain.requests} requests (the rest came from .etrain-cache/geo)"
    )


def build_rail_lines(hops: dict, stations: dict) -> dict:
    coords = {code: (stn["lng"], stn["lat"]) for code, stn in stations.items()}
    edges = {key: hop["km"] for key, hop in hops.items()}  # (code_a, code_b) -> km
    print(f"Rail lines: {len(edges)} hops between consecutive stops")

    graph = defaultdict(dict)
    for (a, b), km in edges.items():
        graph[a][b] = km
        graph[b][a] = km

    # express trains skip stations, so their consecutive stops are chords across
    # the real line. drop any hop that other stations cover almost as directly,
    # longest first so the detours only ever use shorter hops
    dropped = set()
    for (a, b), km in sorted(edges.items(), key=lambda edge: -edge[1]):
        del graph[a][b], graph[b][a]
        factor = (
            ETRAIN_DETOUR_FACTOR
            if hops[(a, b)]["src"].startswith("etrain")
            else DETOUR_FACTOR
        )
        if has_detour(graph, coords, a, b, km * factor):
            dropped.add((a, b))
        else:
            graph[a][b] = km
            graph[b][a] = km
    print(f"Rail lines: dropped {len(dropped)} express hops, {len(edges) - len(dropped)} left")

    seen = set()
    lines = []
    for node in list(graph):
        if len(graph[node]) == 2:
            continue  # middle of a line, walked from its ends
        for nxt in graph[node]:
            if frozenset((node, nxt)) not in seen:
                lines.append(walk_line(graph, seen, node, nxt))
    for node in list(graph):  # whatever is left are loops without junctions
        for nxt in graph[node]:
            if frozenset((node, nxt)) not in seen:
                lines.append(walk_line(graph, seen, node, nxt))

    print(f"Rail lines: {len(lines)} polylines")
    return {
        "source": f"{DATAMEET_SCHEDULES_URL}, gaps filled from etrain.info schedules",
        "licence": "ODbL, DataMeet India community (datameet hops)",
        "built_by": "geo_parser.py",
        "note": (
            "lines are station codes in order, positions come from stations_geo.json. "
            "hops are the drawn connections between neighbouring stations, src says "
            "where each came from (datameet, or the etrain.info train whose route "
            "added it). dropped_hops are express shortcuts removed because stations "
            "in between cover them. Wrong line? add its hop to EXCLUDED_HOPS in "
            "geo_parser.py"
        ),
        "lines": [
            {"id": i, "from": line[0], "to": line[-1], "stations": line}
            for i, line in enumerate(lines)
        ],
        "hops": {
            hop_key(*key): {"km": round(hops[key]["km"], 1), "src": hops[key]["src"]}
            for key in sorted(hops)
            if key not in dropped
        },
        "dropped_hops": {
            hop_key(*key): {"km": round(hops[key]["km"], 1), "src": hops[key]["src"]}
            for key in sorted(dropped)
        },
    }


def to_json(data, indent=0) -> str:
    # like json.dumps(indent=...), except lists of plain values and coordinates stay
    # on one line, so each region / state / line / hop is one line to search for
    pad = "  " * (indent + 1)
    if isinstance(data, dict) and not any(
        isinstance(v, dict) or (isinstance(v, list) and any(isinstance(x, dict) for x in v))
        for v in data.values()
    ):
        return json.dumps(data, separators=(", ", ":"))  # a station, hop, line: one line
    if isinstance(data, dict):
        items = [f"{pad}{json.dumps(k)}: {to_json(v, indent + 1)}" for k, v in data.items()]
        return "{\n" + ",\n".join(items) + "\n" + "  " * indent + "}"
    if isinstance(data, list) and any(isinstance(v, dict) for v in data):
        items = [pad + to_json(v, indent + 1) for v in data]
        return "[\n" + ",\n".join(items) + "\n" + "  " * indent + "]"
    return json.dumps(data, separators=(",", ":"))


def save_json(path: Path, data):
    with open(path, "w") as f:
        f.write(to_json(data))
    print(f"Saved {path} ({path.stat().st_size / 1e6:.2f} MB)")


def main():
    with open(STATIONS_FILE, "r") as f:
        known = json.load(f)
    with open(NSG_FILE, "r") as f:
        nsg = json.load(f)

    stations = build_geo(fetch_wikidata(), fetch_datameet(), known, nsg)
    stations = dict(sorted(stations.items()))
    save_json(GEO_FILE, stations)

    missing = [code for code in known if code not in stations]
    print(
        f"{len(known) - len(missing)}/{len(known)} stations in {STATIONS_FILE} are on the map"
    )
    print(f"Not on the map: {missing}")

    print("Fetching state borders...")
    states = build_state_borders(fetch_bytes(STATES_SHP_URL), fetch_bytes(STATES_DBF_URL))
    save_json(STATES_FILE, states)

    print("Fetching India outline...")
    save_json(OUTLINE_FILE, build_outline(fetch_json(OUTLINE_URL), states))

    print("Fetching train schedules (~80 MB)...")
    routes = datameet_routes(fetch_json(DATAMEET_SCHEDULES_URL))
    hops = hops_from_routes(routes, stations, "datameet")
    asyncio.run(fill_gaps_from_etrain(stations, known, hops))
    save_json(RAIL_LINES_FILE, build_rail_lines(hops, stations))


if __name__ == "__main__":
    main()
