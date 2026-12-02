import datetime
import re
import urllib.parse

import bs4

from etrainlib.constants import (
    ETrainAllTrainsConfig,
    ETrainArrivalDepartureConfig,
)

# "13:17, 01 Dec 2026 (-2:50h)", the bracket is the delay for a time already
# run, (ETA) / (ETD) for one still expected
RS_TIME = re.compile(r"(\d{1,2}:\d{2}), (\d{1,2} \w{3})\s*(\d{4})\s*(?:\(([^)]*)\))?")
RS_KINDS = {  # what a running status cell says instead of a time
    "SOURCE": "source",
    "DESTINATION": "destination",
    "CANCELLED": "cancelled",  # the whole train
    "CANCEL": "cancel",  # a partially cancelled stretch
    "DIVERTED": "diverted",
}


def parse_schedule(dt):
    day = dt.split(" ")[2].strip(")")
    if dt.lower().startswith("source"):
        return "Source", day
    elif dt.lower().startswith("dest"):
        return "Destination", day
    _time = dt.split(" ")[0]
    return _time, day


def parse_live_link(link) -> tuple[str | None, datetime.date | None]:
    # the train name's link on the board: live="train=N&atstn=SRC&date=dd-mm-yyyy&final=1"
    if not link:
        return None, None
    query = urllib.parse.parse_qs(link.get("live", ""))
    stn = query.get("atstn", [None])[0]
    try:
        date = datetime.datetime.strptime(query["date"][0], "%d-%m-%Y").date()
    except (KeyError, ValueError):
        date = None
    return stn, date


def parse_rs_cell(text: str) -> dict:
    # a time with its bracket, or a word like CANCEL, or "--" for nothing
    text = " ".join(text.split())
    match = RS_TIME.match(text)
    if match:
        hhmm, day_month, year, note = match.groups()
        when = datetime.datetime.strptime(
            f"{hhmm} {day_month} {year}", "%H:%M %d %b %Y"
        )
        note = note or ""
        return {
            "kind": "time",
            "time": when,
            "note": note,
            "actual": note not in ("ETA", "ETD"),
        }
    kind = next(
        (kind for word, kind in RS_KINDS.items() if text.upper().startswith(word)),
        "none",
    )
    return {"kind": kind, "time": None, "note": "", "actual": False}


def parse_rs_row(table_row) -> dict:
    # a running status row, a halting station (odd / even) or one it runs through (itmd)
    tds = table_row.find_all("td", recursive=False)
    number = tds[0].get_text(strip=True)
    circle = tds[1].find("div", class_="vcircle")
    marker = tds[1].find("div", class_="vtrain")
    name = tds[2].find("div", class_="fixwelps")
    kms = tds[2].find("div", class_="fixw70")
    pf = re.search(r"Platform:\s*(\S+)", tds[2].get_text(" "))
    try:
        kms = int(kms.get_text(strip=True).split(" ")[0])
    except (AttributeError, ValueError):
        kms = None
    # A and D labels in one cell, their times in the same order in the next
    labels = [div.get_text(strip=True) for div in tds[3].find_all("div")]
    cells = [div.get_text(" ") for div in tds[-1].find_all("div", recursive=False)]
    times = dict(zip(labels, cells))
    return {
        "halt": "itmd" not in (table_row.get("class") or []),
        "index": number if number.isdigit() else None,
        "name": name.get_text(strip=True) if name else "",
        "kms": kms,  # from where the train is now, minus behind it
        "pf": pf.group(1) if pf else "",
        "passed": bool(circle and "vcircle-g" in circle.get("class", [])),
        "here": marker is not None,
        "running": bool(marker and "vtrainrun" in marker.get("class", [])),
        "arr": parse_rs_cell(times.get("A", "")),
        "dep": parse_rs_cell(times.get("D", "")),
    }


class ETrainParser:
    @staticmethod
    def _parse_larrdep_data(json_resp, config: ETrainArrivalDepartureConfig):
        soup = bs4.BeautifulSoup(json_resp["data"], "html.parser")
        parsed_trains = []
        for table_row in soup.findAll("tr"):
            table_row: bs4.Tag
            train_info = table_row.find_all_next("td")
            train_info = [x.get_text().strip() for x in train_info]
            start_stn, start_date = parse_live_link(
                table_row.find("a", attrs={"live": True})
            )
            train_info = {
                "train_no": train_info[0],
                "train_name": train_info[1],
                "src": train_info[2],
                "dest": train_info[3],
                "tt_arr": train_info[4],
                "tt_dept": train_info[5],
                "tt_pf": train_info[6],
                "tt_halt": train_info[7],
                "exp_arr": train_info[8],
                "exp_arr_delay": train_info[9],
                "exp_dept": train_info[10],
                "exp_dept_delay": train_info[11],
                # get_running_status's arguments for the run that's on the board
                "start_stn": start_stn,
                "start_date": start_date,
            }
            if config.exclude_local and "LOCAL" in train_info["train_name"]:
                continue
            if config.exclude_memu and "MEMU" in train_info["train_name"]:
                continue
            if config.exclude_fast_emu and "FAST EMU" in train_info["train_name"]:
                continue
            if config.exclude_parcel_services and "JPP" in train_info["train_name"]:
                continue
            parsed_trains.append(train_info)
        return parsed_trains[: config.limit]

    @staticmethod
    def _parse_train_schedule_info(json_resp):
        train_soup = bs4.BeautifulSoup(json_resp["data"]["ldata"], "html.parser")
        sublowerdata = train_soup.find(id="sublowerdata")
        if not sublowerdata:
            return []
        table_rows = sublowerdata.find("table").find_all("tr")

        stations = []
        for table_row in table_rows[1:]:
            table_row: bs4.PageElement
            sta_info = [
                x.strip()
                for x in table_row.get_text(" ; ").split(" ; ")
                if not str(x).isspace()
            ]
            dist = sta_info[3].split(" ")[0].strip()
            pf = sta_info[4].split(":")[1].strip()
            arr, a_day = parse_schedule(sta_info[7])
            dept, d_day = parse_schedule(sta_info[8])

            station = {
                "index": sta_info[0],
                "code": sta_info[1],
                "name": sta_info[2],
                "dist": dist,
                "pf": pf,
                "a": arr,
                "d": dept,
                "a_day": a_day,
                "d_day": d_day,
            }
            stations.append(station)
        return stations

    @staticmethod
    def _parse_coach_position(json_resp):
        train_soup = bs4.BeautifulSoup(json_resp["data"]["ldata"], "html.parser")
        table_rows = train_soup.find_all(attrs={"class": "rake"})
        positions = {}
        for table_row in table_rows[1:]:
            table_row: bs4.PageElement
            parent = table_row.find_parent()
            if not parent or not parent.get_text():
                continue
            coach_pos = parent.get_text(" ; ").split(" ; ")
            positions[coach_pos[0]] = coach_pos[1]
        return positions

    @staticmethod
    def _parse_running_status_data(json_resp):
        # every station on the route in order, the train's position is the row
        # with "here", a not started or cancelled train has none
        train_soup = bs4.BeautifulSoup(json_resp["data"], "html.parser")
        status = {"banner": "", "age": None, "stations": []}
        banner = train_soup.select_one("td.hodd")
        if banner:
            status["banner"] = " ".join(banner.get_text(" ").split())
        old = train_soup.find(string=re.compile("old data"))
        if old:
            age = re.search(r"Updated (.+ ago)", old)
            status["age"] = age.group(1).strip() if age else old.strip()
        sublowerdata = train_soup.find(id="sublowerdata")
        first = sublowerdata.find("table") if sublowerdata else None
        route = first.find_next_sibling("table") if first else None
        if not route:
            return status
        for table_row in route.find_all("tr", recursive=False):
            classes = table_row.get("class") or []
            if not {"odd", "even", "itmd"} & set(classes):
                continue  # the heading
            status["stations"].append(parse_rs_row(table_row))
        return status

    @staticmethod
    def _parse_all_trains_data(json_resp, config: ETrainAllTrainsConfig):
        soup = bs4.BeautifulSoup(json_resp["data"]["udata"], "html.parser")
        parsed_trains = []
        trainlist = soup.find(attrs={"class": "trainlist"})
        trows = trainlist.find_all("tr") if trainlist else []
        for table_row in trows:
            table_row: bs4.PageElement

            if len(parsed_trains) >= config.limit:
                break

            train_info = table_row.get_text(" ; ").split(" ; ")
            train_info = {
                "train_no": train_info[0],
                "train_name": train_info[1],
                "src": train_info[2],
                "dest": train_info[3],
                "tt_arr": train_info[4],
                "tt_dept": train_info[5],
                "tt_halt": train_info[6],
                "running_days": train_info[7:14],
                "classes": train_info[14:],
            }
            if config.weekday != -1:
                if train_info["running_days"][config.weekday] == "X":
                    continue

            parsed_trains.append(train_info)
        return parsed_trains
