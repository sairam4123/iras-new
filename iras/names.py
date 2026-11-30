import heapq
import json

from . import DATA, ROOT

STATION_FILE = DATA / "stations.json"  # grows as schedules are fetched
STATIONS_GEO_PATH = ROOT / "dataset" / "station" / "stations_geo.json"
NSG_DATA_PATH = ROOT / "dataset" / "station" / "nsg_data.json"

# station name words, "MANGALORE CNTL" -> "Mangalore Central"
NAME_ABBREVIATIONS = {
    "JN": "Junction",
    "JN.": "Junction",
    "J": "Junction",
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

# never spoken, in any language
DROP_WORDS = {"junction"}

# spoken station names that beat wikidata, for labels that are wrong to say out loud
SPOKEN_NAMES = {
    "SBC": "KSR Bengaluru City",
    "VGLJ": "Veerangana Laxmibai Jhansi",
    "STM": "Saint Thomas Mount",
    "GOC": "Ponmalai",
    "UBL": "Shree Siddharoodha Swamiji Hubballi",
    "GVN": "Rajahmundry",
    "TUNI": "Tuni",
    "BAP": "Belapur",
    "DDU": "Pandit Deen Dayal Upadhyaya",
    "DADN": "Doctor Ambedkar Nagar",
}

# train name words, matched as whole words, longest first
TRAIN_WORDS = {
    ("VANDE", "BHARAT", "EXP"): "vande bharat express",
    ("VANDE", "BHARAT"): "vande bharat express",
    ("VB", "EXP"): "vande bharat express",
    ("SMPRK", "KRNTI"): "sampark kranti",
    ("JS",): "jan shatabdi",
    ("SF",): "superfast",
    ("EX",): "express",
    ("EXP",): "express",
    ("SPL",): "special",
    ("PCET",): "parcel cargo express train",
    ("SEMI",): "semi fast",
    ("FAST",): "fast local train",
}
LONGEST_TRAIN_WORDS = max(len(words) for words in TRAIN_WORDS)

coach_pos_abbv = {
    "PWR": "P W R",
    "GN": "General Compartment",
    "SLRD": "S L R D",
    "PC": "Pantry Car",
    "GRD": "S L R D",
}

# filled by load(), station code -> name
etrain_names: dict[str, str] = {}
geo_names: dict[str, str] = {}
nsg_data: dict[str, int] = {}


def load():
    global etrain_names, geo_names, nsg_data
    stations = json.loads(STATION_FILE.read_text())
    etrain_names = {code: sta["name"] for code, sta in stations.items()}
    stations_geo = json.loads(STATIONS_GEO_PATH.read_text())
    geo_names = {
        code: sta["display_name"]
        for code, sta in stations_geo.items()
        if sta.get("display_name")
    }
    nsg_data = json.loads(NSG_DATA_PATH.read_text())


def expand_name(name: str) -> str:
    # "MANGALORE CNTL" -> "Mangalore Central", "Kota Junction" -> "Kota"
    words = []
    for word in name.replace("-", " ").split():
        word = NAME_ABBREVIATIONS.get(word.upper(), word)
        if word.lower() not in DROP_WORDS:
            words.append(word)
    return " ".join(words)


def spoken_station(code: str) -> str:
    # override, then wikidata, then etrain.info's name, else the text we were given
    name = SPOKEN_NAMES.get(code) or geo_names.get(code) or etrain_names.get(code, code)
    return expand_name(name).lower()


def spoken_train_name(train_name: str) -> str:
    # "MS QLN EXP" -> "chennai egmore kollam express"
    words = train_name.replace("-", " ").upper().split()
    spoken = []
    i = 0
    while i < len(words):
        for size in range(LONGEST_TRAIN_WORDS, 0, -1):
            key = tuple(words[i : i + size])
            if key in TRAIN_WORDS:
                spoken.append(TRAIN_WORDS[key])
                i += size
                break
        else:
            # train words go first, so "SPL" is special and not a station
            word = words[i]
            if word in etrain_names:
                spoken.append(spoken_station(word))
            else:
                spoken.append(expand_name(word).lower())
            i += 1
    return " ".join(word for word in spoken if word)


def build_train_metadata(train, arr_time, dep_time):
    train_info = {
        "train": (
            {
                "no": train["train_no"],
                "name": spoken_train_name(train["train_name"]),
                "src": spoken_station(train["src"]),
                "dest": spoken_station(train["dest"]),
                "pf": train["tt_pf"],
            }
            | (
                {
                    "arr_hr": str(arr_time.strftime("%H")).removeprefix("0"),
                    "arr_min": str(arr_time.strftime("%M")).removeprefix("0"),
                }
                if arr_time
                else {}
            )
            | (
                {
                    "dept_hr": str(dep_time.strftime("%H")).removeprefix("0"),
                    "dept_min": str(dep_time.strftime("%M")).removeprefix("0"),
                }
                if dep_time
                else {}
            )
        )
    }

    return train_info


def update_station_map_with(schedule):
    # remember stations seen in train schedules, for codes in later train names
    stations = json.loads(STATION_FILE.read_text())
    stations.update(
        {sta["code"]: {"code": sta["code"], "name": sta["name"]} for sta in schedule}
    )
    STATION_FILE.write_text(json.dumps(stations))
    etrain_names.update({sta["code"]: sta["name"] for sta in schedule})


def build_via_stations(schedule: list, curr: str, n_via=5) -> list[str]:
    schedule_codes = [sta["code"] for sta in schedule]
    schedule_distances = {sta["code"]: sta.get("dist", 0) for sta in schedule}

    curr_idx = schedule_codes.index(curr)

    forward_heap = schedule_codes[curr_idx + 1 : -1]
    forward = heapq.nsmallest(
        n_via,
        forward_heap,
        key=lambda c: (nsg_data.get(c, 99999), schedule_distances.get(c, 0)),
    )

    print(
        "Forward via before sort:",
        forward_heap,
        [nsg_data.get(c, 99999) for c in forward_heap],
    )

    forward.sort(key=lambda c: int(schedule_distances.get(c, 0)))

    return forward
