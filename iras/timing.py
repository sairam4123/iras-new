import datetime

from .build import TYPE_NAMES, TYPES

LATE_AFTER = 5  # minutes, a train this late or less is said to be on time
# minutes before the arrival, the arrival says the delay until then, after that
# the time and platform alone, the train is close
DELAY_SAID_UNTIL = 12


def closest_date(day: int, cur_time: datetime.datetime) -> datetime.date:
    # etrain.info only gives the day of the month, so pick the month (last, this
    # or next) that puts it closest to now, "1" seen on Nov 30 is Dec 1
    dates = []
    for month_step in (-1, 0, 1):
        month = cur_time.month + month_step
        year = cur_time.year + (month - 1) // 12
        month = (month - 1) % 12 + 1
        try:
            dates.append(datetime.date(year, month, day))
        except ValueError:
            continue  # no such day in that month, like Nov 31
    return min(dates, key=lambda date: abs(date - cur_time.date()))


def parse_day_time(
    time_str: str, day: int, cur_time: datetime.datetime
) -> datetime.datetime:
    date = closest_date(day, cur_time)
    return datetime.datetime.strptime(time_str, "%H:%M").replace(
        date.year, date.month, date.day, second=cur_time.second
    )


def nearest_time(hhmm: str, near: datetime.datetime) -> datetime.datetime:
    # "HH:MM" on the day, yesterday, today or tomorrow, that puts it closest to
    # near, ValueError for anything that isn't a time, like "--"
    clock = datetime.datetime.strptime(hhmm.strip(), "%H:%M").time()
    times = [
        datetime.datetime.combine(near.date() + datetime.timedelta(days=step), clock)
        for step in (-1, 0, 1)
    ]
    return min(times, key=lambda when: abs(when - near))


def board_time_text(when: datetime.datetime) -> str:
    # etrain.info's own "HH:MM, D Mon", so parse_arrdep_time reads it back
    return f"{when:%H:%M}, {when.day} {when:%b}"


def delay_since(when: datetime.datetime, sch: str) -> str | None:
    # etrain.info's "HH:MM" late or "RT", from the timetable's "HH:MM" on the day
    # closest to when, None where there's no timetable time
    try:
        sch_time = nearest_time(sch, when)
    except ValueError:
        return None
    minutes = int((when - sch_time).total_seconds() // 60)
    if minutes <= 0:
        return "RT"  # etrain.info has no early, the board says on time
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def split_delay(delay: str) -> tuple[int, int] | None:
    # etrain.info gives "RT" (right time) or how late as "HH:MM", None for anything else
    if not delay or delay == "RT":
        return 0, 0
    try:
        hr, min_ = (int(part) for part in delay.split(":"))
    except ValueError:
        return None
    return hr, min_


def delay_minutes(delay: str) -> int:
    # something new counts as on time, nothing is said that isn't known
    hr, min_ = split_delay(delay) or (0, 0)
    return hr * 60 + min_


def delay_text(delay: str) -> str:
    parts = split_delay(delay)
    if parts is None:
        return delay  # something new, show it as it is
    hr, min_ = parts
    if not hr and not min_:
        return "On time"
    if not hr:
        return f"{min_} min late"
    if not min_:
        return f"{hr} h late"
    return f"{hr} h {min_} min late"


def clock_text(when: datetime.datetime | None, cur_time: datetime.datetime) -> str:
    # the date only when it isn't today, a late night train can run into tomorrow
    if when is None:
        return "–"
    if when.date() == cur_time.date():
        return f"{when:%H:%M}"
    return f"{when:%H:%M} ({when.day} {when:%b})"


def late_text(minutes: int | None) -> str:
    # minus is early, the running status's delays are worked out in minutes
    if minutes is None:
        return ""
    text = delay_text(f"{abs(minutes) // 60}:{abs(minutes) % 60:02d}")
    return text.replace("late", "early") if minutes < 0 else text


def short_delay(minutes: int | None) -> str:
    # "+13m" late, "-2m" early, "+2h 50m", nothing when it's on time
    if not minutes:
        return ""
    sign = "+" if minutes > 0 else "-"
    hr, min_ = divmod(abs(minutes), 60)
    if not hr:
        return f"{sign}{min_}m"
    return f"{sign}{hr}h {min_}m" if min_ else f"{sign}{hr}h"


def sch_text(when: datetime.datetime | None, start: datetime.date | None) -> str:
    # the day of the run only after the first, like the schedule
    if when is None:
        return "–"
    day = (when.date() - start).days + 1 if start else 1
    return f"{when:%H:%M}" if day <= 1 else f"{when:%H:%M} (Day {day})"


RS_WORDS = {"cancel": "Cancelled", "cancelled": "Cancelled", "diverted": "Diverted"}


def rs_text(cell: dict, cur_time: datetime.datetime) -> str:
    # a running status time, or why there isn't one
    if cell["kind"] == "time":
        return clock_text(cell["time"], cur_time)
    return RS_WORDS.get(cell["kind"], "–")


def board_delay(row: dict) -> str:
    # how late it arrives, or leaves for trains that start here
    return delay_text(row["arr_delay"] if row["exp_arr"] else row["dep_delay"])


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
            arr = parse_day_time(arr_time, arr_day, cur_time)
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
            dept = parse_day_time(dept_time, dept_day, cur_time)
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
        if arr_time > cur_time and (arr_time - cur_time).total_seconds() < 2 * 60:
            msg_type = TYPES["arrival_on"]
        elif arr_time > cur_time and (arr_time - cur_time).total_seconds() < 7 * 60:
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
        elif arr_time > cur_time and (arr_time - cur_time).total_seconds() < 7 * 60:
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


def says_delay(arr_time: datetime.datetime | None, cur_time: datetime.datetime) -> bool:
    return (
        arr_time is not None
        and (arr_time - cur_time).total_seconds() >= DELAY_SAID_UNTIL * 60
    )


def ann_type_for(ann_type: int, train, delay_said: bool) -> int:
    # the template a stage's audio is made from, the arrival says the delay or
    # that it's on time, ready for departure only says it when it's late
    stage = TYPE_NAMES[ann_type]
    if stage in ("arrival", "arrival_middle") and delay_said:
        late = delay_minutes(train["exp_arr_delay"]) > LATE_AFTER
        return TYPES[f"{stage}_late" if late else f"{stage}_on_time"]
    dept_late = delay_minutes(train["exp_dept_delay"]) > LATE_AFTER
    if stage == "departure_ready" and dept_late:
        return TYPES["departure_ready_late"]
    return ann_type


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
