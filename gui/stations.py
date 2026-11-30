import json

from fuzzywuzzy import fuzz, process

from iras import DATA, ROOT

STATIONS_FILE = DATA / "stations.json"
GEO_FILE = ROOT / "dataset" / "station" / "stations_geo.json"
MAP_LAYER_FILES = {
    "outline": ROOT / "dataset" / "station" / "india_outline.json",
    "states": ROOT / "dataset" / "station" / "state_borders.json",
    "rail_lines": ROOT / "dataset" / "station" / "rail_lines.json",
}  # all built by geo_parser.py

# NSG 1-3 stations win close fuzzy matches, "MADURI" -> Madurai over Mandurai
MAJOR_STATION_BONUS = 8

# "code" -> etrain.info name, "code|display" -> display name, both upper case and
# without " JN" / " JUNCTION", see load_stations
SEARCH_CHOICES: dict[str, str] = {}


def load_stations() -> dict[str, dict]:
    global SEARCH_CHOICES
    with open(GEO_FILE, "r") as f:
        stations = json.load(f)

    # stations.json has the names etrain.info uses, and grows as schedules are fetched
    with open(STATIONS_FILE, "r") as f:
        known = json.load(f)
    for code, stn in known.items():
        if code in stations:
            stations[code]["name"] = stn["name"]
        else:
            stations[code] = {
                "code": code,
                "name": stn["name"],
                "lat": None,  # not on the map, only reachable through search
                "lng": None,
                "nsg": None,
                "state": None,
                "src": None,
            }

    # search both names, so "TIRUCHIRAPPALLI" finds etrain.info's "TIRUCHCHIRAPALI".
    # " JN" only drags the score down, same reason player.py drops it from spoken names
    SEARCH_CHOICES = {}
    for code, stn in stations.items():
        SEARCH_CHOICES[code] = stn["name"].removesuffix(" JN")
        display = station_name(stn).upper().removesuffix(" JUNCTION")
        if display != SEARCH_CHOICES[code]:
            SEARCH_CHOICES[f"{code}|display"] = display
    return stations


def station_name(stn: dict) -> str:
    # what people see: wikidata's spelling when there is one, else etrain.info's
    return stn.get("display_name") or stn["name"].title()


def load_map_layers(stations: dict[str, dict]) -> dict[str, list]:
    # the files are labelled for people (regions, states, station codes), the map
    # only needs the shapes: [lng, lat] rings and rail lines
    data = {}
    for name, path in MAP_LAYER_FILES.items():
        with open(path, "r") as f:
            data[name] = json.load(f)

    rail_lines = []
    for line in data["rail_lines"]["lines"]:
        coords = [
            [stations[code]["lng"], stations[code]["lat"]]
            for code in line["stations"]
            if code in stations and stations[code]["lat"] is not None
        ]
        if len(coords) >= 2:
            rail_lines.append(coords)

    return {
        "outline": [r for region in data["outline"]["regions"] for r in region["rings"]],
        "states": [r for state in data["states"]["states"] for r in state["rings"]],
        "rail_lines": rail_lines,
    }


def nsg_label(nsg: int | None) -> str | None:
    # reverse of nsg_mapping in dataset_parser.py
    if nsg is None:
        return None
    if nsg <= 6:
        return f"NSG-{nsg}"
    if nsg <= 12:
        return f"SG-{nsg - 6}"
    return f"HG-{nsg - 12}"


def search_stations(query: str, stations: dict[str, dict], limit=8) -> list[str]:
    query = query.strip().upper()
    if not query:
        return []

    results = [query] if query in stations else []  # exact code match goes first

    # then names (either of them) starting with the query, bigger stations first
    prefix = {
        key.split("|")[0] for key, name in SEARCH_CHOICES.items() if name.startswith(query)
    }
    prefix.discard(query)
    results += sorted(
        prefix, key=lambda code: (stations[code]["nsg"] or 99, stations[code]["name"])
    )[:limit]

    # fill whatever is left with fuzzy matches, catches typos like "TAMBRAM"
    if len(results) < limit:
        # dict choices give (name, score, key), the stubs only know about 2-tuples
        matches: list[tuple[str, int, str]] = process.extract(
            query, SEARCH_CHOICES, scorer=fuzz.ratio, limit=limit * 4
        )  # type: ignore
        scored = [
            (score + (MAJOR_STATION_BONUS if (stations[code]["nsg"] or 99) <= 3 else 0), code)
            for _, score, key in matches
            for code in [key.split("|")[0]]
        ]
        for _, code in sorted(scored, key=lambda s: s[0], reverse=True):
            if code not in results:
                results.append(code)
    return results[:limit]
