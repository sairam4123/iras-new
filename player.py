import datetime

from etrainlib import async_default_captcha_resolver
from etrainlib._async import ETrainAPIAsync

from iras import build, names
from iras.build import TYPES

build.load()


def parse_arrdep_time(
    train, cur_time: datetime.datetime
) -> tuple[datetime.datetime | None, datetime.datetime | None]:
    arr_time = str(train["exp_arr"])
    source = arr_time.lower().startswith("source")
    if not source:
        arr_time, arr_day = str(train["exp_arr"]).split(", ")
        arr_day = int(arr_day.split(" ")[0])
        if not arr_time:
            arr = None
        else:
            arr = datetime.datetime.strptime(arr_time, "%H:%M").replace(
                cur_time.year, cur_time.month, arr_day, second=cur_time.second
            )
    else:
        arr = None

    dept_time = str(train["exp_dept"])
    dest = dept_time.lower().startswith("dest")

    if not dest:
        dept_time, dept_day = str(train["exp_dept"]).split(", ")
        dept_day = int(dept_day.split(" ")[0])
        if not dept_time:
            dept = None
        else:
            dept = datetime.datetime.strptime(dept_time, "%H:%M").replace(
                cur_time.year, cur_time.month, dept_day, second=cur_time.second
            )
    else:
        dept = None
    return arr, dept


def split_time(time_str: str) -> tuple[str, str]:
    time_str = time_str.strip()
    if not time_str:
        return "", ""
    if ":" not in time_str:
        return time_str, ""
    hr, min_ = time_str.split(":")
    return hr.lstrip("0"), min_.lstrip("0")


def choose_msg(train, cur_time: datetime.datetime) -> int | None:
    arr_time, dep_time = parse_arrdep_time(train, cur_time)
    print(arr_time, dep_time, cur_time, "TIME CHECK")
    if arr_time is None and dep_time is None:
        return TYPES["no_info"]
    if arr_time is not None and dep_time is not None and arr_time > dep_time:
        return None  # Invalid data, arrival time cannot be greater than departure time.
    if (
        arr_time is not None
        and dep_time is not None
        and arr_time < cur_time
        and dep_time < cur_time
    ):
        return None  # Invalid data, both arrival and departure times are in the past.
    msg_type = None
    if (
        arr_time is None and dep_time is not None
    ):  # Train is originating from here and going somewhere.
        if dep_time > cur_time and (dep_time - cur_time).total_seconds() < 3 * 60:
            msg_type = TYPES["departure_ready"]
        elif dep_time > cur_time and (dep_time - cur_time).total_seconds() < 60 * 60:
            msg_type = TYPES["departure"]
        print(
            arr_time,
            dep_time,
            cur_time,
            (dep_time - cur_time).total_seconds(),
            "Train originates here.",
        )
    elif (
        arr_time is not None and dep_time is None
    ):  # Coming from somewhere and not originating here.
        if arr_time > cur_time and (arr_time - cur_time).total_seconds() < 3 * 60:
            msg_type = TYPES["arrival_on"]
        elif arr_time > cur_time and (arr_time - cur_time).total_seconds() < 10 * 60:
            msg_type = TYPES["arrival_shortly"]
        elif arr_time > cur_time and (arr_time - cur_time).total_seconds() < 30 * 60:
            msg_type = TYPES["arrival"]
        print(
            arr_time,
            dep_time,
            cur_time,
            (arr_time - cur_time).total_seconds(),
            "Train terminates here.",
        )
    elif (
        arr_time is not None and dep_time is not None
    ):  # Train is coming from somewhere going somewhere, dunno where :)
        if arr_time > cur_time and (arr_time - cur_time).total_seconds() < 2 * 60:
            msg_type = TYPES["arrival_on_middle"]
            print("Generating arriving on message.")
        elif arr_time > cur_time and (arr_time - cur_time).total_seconds() < 10 * 60:
            msg_type = TYPES["arrival_shortly_middle"]
            print("Generating arriving shortly message.")
        elif arr_time > cur_time and (arr_time - cur_time).total_seconds() < 30 * 60:
            msg_type = TYPES["arrival_middle"]
            print("Generating arrival message")

        if dep_time > cur_time and (dep_time - cur_time).total_seconds() < 3 * 60:
            msg_type = TYPES["departure_ready"]
            print("Generating departing ready")

        elif (
            dep_time > cur_time
            and cur_time > arr_time
            and (dep_time - cur_time).total_seconds() < 60 * 60
        ):
            msg_type = TYPES["departure"]
            print("Generating scheduled for departure message.")

        if (
            arr_time < cur_time
            and dep_time > cur_time
            and (dep_time - cur_time).total_seconds() > 2 * 60
        ):
            msg_type = TYPES["on_platform"]

        print(
            arr_time,
            dep_time,
            cur_time,
            (arr_time - cur_time).total_seconds(),
            (dep_time - cur_time).total_seconds(),
        )
    return msg_type


def choose_priority_time(
    train: dict, cur_time: datetime.datetime
) -> datetime.datetime | None:
    arr_time, dep_time = parse_arrdep_time(train, cur_time)

    # if train hasn't arrived yet, prioritize arrival time
    if arr_time and arr_time > cur_time:
        return arr_time
    # else, if train has arrived but hasn't departed yet, prioritize departure time
    if dep_time and dep_time > cur_time:
        return dep_time

    # else, return current time (train has already departed, or terminated here)
    return cur_time


async def main(
    station_name: str,
    stn_code: str,
    time: datetime.datetime | None = None,
    captcha_resolver=None,
):
    time =time or datetime.datetime.now()
    async with ETrainAPIAsync(
        captcha_resolver=captcha_resolver or async_default_captcha_resolver
    ) as etrain:
        trains = await etrain.get_live_station(stn_code, station_name)
        for train in trains:
            if not train["tt_pf"] or train["tt_pf"].startswith("-"):
                print(
                    "Ignoring train with no platform number:",
                    train["train_no"],
                    train["train_name"],
                    train["tt_pf"],
                )
                continue

            ann_type = choose_msg(train, cur_time=time)
            arr_time, dep_time = parse_arrdep_time(train, time)
            if not ann_type:
                continue

            train_info = names.build_train_metadata(train, arr_time, dep_time)

            print("Getting train schedule...")
            schedule: list = await etrain.get_train_schedule(
                train["train_no"], train["train_name"].replace(" ", "-")
            )
            if schedule:
                print("Updating station map...")
                names.update_station_map_with(schedule)

                via_stns = names.build_via_stations(schedule, stn_code)
                print("Via stations codes:", via_stns)
                via_stns = [
                    names.replace_abbvs(
                        names.station_map.get(code, code), names.station_abbvs
                    )
                    .strip()
                    .lower()
                    for code in via_stns
                ]
                print("Via stations:", via_stns)
                train_info["train"]["via"] = via_stns

            print("Generating announcement...")
            ann_file = await build.build_announcement(
                train["train_no"], train["train_name"], ann_type, train_info["train"]
            )
            # if dep_time is not available, then send the arrival time
            # prioritize arrivals otherwise departures

            priority_time = choose_priority_time(train, time)
            yield [ann_file, priority_time, ann_type, train_info]

