import heapq
import json

from . import ROOT

STATION_FILE = ROOT / "stations.json"
NSG_DATA_PATH = ROOT / "dataset" / "station" / "nsg_data.json"

abbvs = {
    " VANDE BHARAT ": " VANDE BHARAT EXPRESS ",
    " VB EXP ": " VANDE BHARAT EXPRESS ",
    " JS ": " JAN SHATABDI ",
    " SF ": " Superfast ",
    " EX ": " Express ",
    " SPL ": " Special ",
    " LOCAL ": " LOCAL ",
    " EXP ": " Express ",
    " SMPRK KRNTI ": " SAMPRAK KRANTI ",
    " PCET ": " PARCEL CARGO EXPRESS TRAIN ",
    " SEMI ": " SEMI FAST ",
    " FAST ": " FAST local train ",
}

station_abbvs = {
    " JN": "",  # remove it to improve stn name performance
    " CNTL": " CENTRAL",
    " Cantt": " CANTONMENT",
    " Cant": " CANTONMENT",
    " RD": " ROAD",
    " JN.": "",  # temp remove it to improve stn name performance
    " HLT": " HALT",
    " NRTH": " NORTH",
    " STH": " SOUTH",
}

coach_pos_abbv = {
    "PWR": "P W R",
    "GN": "General Compartment",
    "SLRD": "S L R D,",
    "PC": "Pantry Car",
    "GRD": "S L R D,",
}

# filled by load(), station code -> spoken name
station_map: dict[str, str] = {}
ann_station_map: dict[str, str] = {}
nsg_data: dict[str, int] = {}


def load():
    global station_map, ann_station_map, nsg_data
    station_map = json.loads(STATION_FILE.read_text())
    station_map = {
        std_c: replace_abbvs(sta["name"]) for std_c, sta in station_map.items()
    }
    ann_station_map = {
        std_c: replace_abbvs(sta, station_abbvs) for std_c, sta in station_map.items()
    }
    nsg_data = json.loads(NSG_DATA_PATH.read_text())


def replace_stn_names(_str: str) -> str:
    str_list = _str.split(" ")
    for index, str_ in enumerate(str_list):
        if str_ in ann_station_map:
            str_list[index] = ann_station_map[str_].lower()
    return " ".join(str_list)


def replace_abbvs(_str: str, abbvs_: dict[str, str] | None = None) -> str:
    abbvs_ = abbvs_ or abbvs
    res = _str
    for abbv in abbvs_:
        res = res.replace(abbv.lower(), abbvs_[abbv].lower())
        res = res.replace(abbv.upper(), abbvs_[abbv].lower())
    return res


def format_train_name(train_name: str):
    src, *dest, name = train_name.strip().split(" ")
    mid = dest
    if "-" in src:
        src, dest = src.split("-")  # handles SRC-DEST
    elif len(dest) == 0:
        dest = ""
    elif len(dest) == 1 and len(mid) == 1:
        dest = dest[0]
        mid = mid[0]

    elif len(dest) >= 2 and len(mid) >= 2:
        dest = " ".join(dest)
        mid = " ".join(mid)
    if mid == dest:
        return replace_stn_names(replace_abbvs(f"{src} {dest} {name} ")).strip()
    return replace_stn_names(
        replace_abbvs(f"{src} {dest} {' '.join(mid)} {name} ")
    ).strip()


def build_train_metadata(train, arr_time, dep_time):
    train_info = {
        "train": (
            {
                "no": train["train_no"],
                "name": format_train_name(train["train_name"] + " "),
                "src": replace_abbvs(replace_stn_names(train["src"] + " ")).strip(),
                "dest": replace_abbvs(replace_stn_names(train["dest"] + " ")).strip(),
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
    global station_map
    station_map = json.loads(STATION_FILE.read_text())
    station_map.update(
        {sta["code"]: {"code": sta["code"], "name": sta["name"]} for sta in schedule}
    )
    STATION_FILE.write_text(json.dumps(station_map))
    station_map = json.loads(STATION_FILE.read_text())
    station_map = {
        std_c: replace_abbvs(sta["name"]) for std_c, sta in station_map.items()
    }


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
