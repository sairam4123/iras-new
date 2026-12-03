import asyncio
import collections
import datetime
import traceback

from etrainlib._async import ETrainAPIAsync
from etrainlib.constants import ETrainArrivalDepartureConfig

from . import build, names, player, settings, timing, vox
from .build import TYPE_NAMES
from .stages import COACH_POS_STAGES, STAGES

# the whole board, which trains to leave out is up to settings.IGNORED_TRAINS
BOARD_CONFIG = ETrainArrivalDepartureConfig(
    exclude_memu=False,
    exclude_local=False,
    exclude_fast_emu=False,
    exclude_parcel_services=False,
    limit=None,  # type: ignore
)
# a time set by hand -> etrain.info's expected time, its delay, the timetable's
TIME_FIELDS = {
    "arr": ("exp_arr", "exp_arr_delay", "tt_arr"),
    "dep": ("exp_dept", "exp_dept_delay", "tt_dept"),
}
TIME_WORDS = {"arr": "arrival", "dep": "departure"}


def aged_priority(entry: dict, now: datetime.datetime) -> int:
    # one level up for every `age` seconds it's been due and not played, never
    # past 1, 0 is for play now
    waited = (now - entry["next_play"]).total_seconds()
    if not entry["age"] or waited <= 0 or entry["priority"] <= 1:
        return entry["priority"]
    return max(1, entry["priority"] - int(waited // entry["age"]))


def play_order(entry: dict, now: datetime.datetime) -> tuple:
    # within a priority the one with the fewest plays in its set goes first,
    # so every train gets a turn before any plays again
    plays_done = STAGES[entry["stage"]]["plays"] - entry["plays_left"]
    return (aged_priority(entry, now), plays_done, entry["time"])


def ann_details(train, arr_time, dep_time, delay_said: bool) -> dict:
    # what the audio is made from, a change in any of it makes it again
    return names.build_train_metadata(train, arr_time, dep_time)["train"] | {
        "arr_delay": names.spoken_delay(timing.delay_minutes(train["exp_arr_delay"])),
        "dept_delay": names.spoken_delay(timing.delay_minutes(train["exp_dept_delay"])),
        "delay_said": delay_said,  # crossing DELAY_SAID_UNTIL changes the template
    }


def sch_time(hhmm, day, start: datetime.date | None) -> datetime.datetime | None:
    # the schedule's "HH:MM" on its day of the run, None for Source / Destination
    try:
        clock = datetime.datetime.strptime(hhmm, "%H:%M").time()
        date = start + datetime.timedelta(days=int(day) - 1)
    except (TypeError, ValueError):
        return None
    return datetime.datetime.combine(date, clock)


def minutes_late(cell: dict, sch: datetime.datetime | None) -> int | None:
    # minus is early, None where there's no time to compare
    if cell["kind"] != "time" or sch is None:
        return None
    return round((cell["time"] - sch).total_seconds() / 60)


def merge_details(train: dict, schedule: list[dict], status: dict) -> dict:
    # the running status's halting stations with the schedule's times next to
    # theirs, the stations it runs through go in the gap before the next halt
    start = train["start_date"]
    by_index = {stop["index"]: stop for stop in schedule}
    no_time = {"kind": "none", "time": None, "note": "", "actual": False}
    rows = status["stations"] or [
        {
            "halt": True,
            "index": stop["index"],
            "name": stop["name"],
            "kms": None,
            "pf": stop["pf"],
            "passed": False,
            "here": False,
            "running": False,
            "arr": no_time,
            "dep": no_time,
        }
        for stop in schedule
    ]  # no running status rows, the schedule alone
    stops = []
    gap = []
    for row in rows:
        if not row["halt"]:
            gap.append(row)
            continue
        stop = by_index.get(row["index"], {})
        sch_arr = sch_time(stop.get("a"), stop.get("a_day"), start)
        sch_dep = sch_time(stop.get("d"), stop.get("d_day"), start)
        stops.append(
            {
                "index": row["index"],
                "code": stop.get("code", "").strip().upper(),
                "name": row["name"] or stop.get("name", ""),
                "pf": row["pf"] or stop.get("pf", ""),
                "sch_arr": sch_arr,
                "sch_dep": sch_dep,
                "arr": row["arr"],
                "dep": row["dep"],
                "arr_late": minutes_late(row["arr"], sch_arr),
                "dep_late": minutes_late(row["dep"], sch_dep),
                "kms": row["kms"],
                "passed": row["passed"],
                "here": row["here"],
                "gap": gap,  # the stations it runs through before this one
                "fraction": None,  # how far into the gap the train is
            }
        )
        gap = []
    for prev, stop in zip(stops, stops[1:]):
        if not any(row["here"] for row in stop["gap"]):
            continue
        if prev["kms"] is None or stop["kms"] is None:
            continue
        span = stop["kms"] - prev["kms"]
        # "kms to go" is from the train, so the last halt behind it is minus
        stop["fraction"] = min(1, max(0, -prev["kms"] / span)) if span > 0 else 0.5
    here = next((row for row in rows if row["here"]), None)
    return {
        "no": train["train_no"],
        "name": train["train_name"],
        "start": start,  # the day it started, day 1 of the schedule
        "banner": status["banner"],
        "here": here["name"] if here else None,
        "running": bool(here and here["running"]),
        "stops": stops,
    }


class Engine:
    # fetches trains, builds their announcements and plays them, frontends
    # (console, Qt) send commands in and listen to events coming out:
    # "log" (str), "trains" (dict), "board" (list), "queue" (list),
    # "now_playing" (entry or None), "fetching" (bool), "muted" (bool),
    # "stopped" (bool).
    # a fetch queues trains straight away, build_loop makes their audio after,
    # "building" on a queue entry or board row is True until it's made

    def __init__(self, stn_code: str, stn_name: str, captcha_resolver):
        self.stn_code = stn_code
        self.stn_name = stn_name
        self.captcha_resolver = captcha_resolver
        self.listeners = []  # fn(kind, data)
        self.trains: dict[str, dict] = {}  # train no -> what was last announced
        self.live: list[dict] = []  # the board as etrain.info gave it, ignored left out
        self.board: list[dict] = []  # every train on the board, see board_row
        self.pf_overrides: dict[str, str] = {}  # train no -> platform set by hand
        # "arr" / "dep" -> train no -> (time set by hand, etrain.info's text then)
        self.time_overrides: dict[str, dict[str, tuple[datetime.datetime, str]]] = {
            "arr": {},
            "dep": {},
        }
        self.queue: dict[str, dict] = {}  # key -> entry, one per train
        self.via_codes: dict[str, list[str]] = {}  # train no -> via station codes
        self.schedules: dict[str, list[dict]] = {}  # train no -> its schedule
        self.coach_pos_hints: dict[str, list[str]] = {}  # train no -> coach positions
        self.unknown_words: dict[str, str] = {}  # train name word -> the name, logged
        self.logs = collections.deque(maxlen=200)
        self.paused = False
        self.stopped = False  # stop() until set_station starts it again
        self.now_playing: dict | None = None
        self.cut_in: list[str] = []  # queue keys that play before anything else
        self.interrupted: str | None = None  # key cut short by announce, plays again
        self.fetching = False
        self.next_fetch: datetime.datetime | None = None  # None until the first fetch
        self.fetch_failed = False  # the last fetch, the board says so while empty
        self.fetch_wake = asyncio.Event()
        self.to_build: set[str] = set()  # train nos waiting for build_loop
        self.build_wake = asyncio.Event()
        # one etrain.info request at a time, so a captcha is only asked once
        self.etrain_lock = asyncio.Lock()
        settings.load()

    # events out

    def emit(self, kind: str, data):
        for listener in self.listeners:
            try:
                listener(kind, data)
            except Exception as e:
                print(f"Listener failed on {kind}: {e}")

    def log(self, msg: str):
        line = f"{datetime.datetime.now():%H:%M:%S} {msg}"
        self.logs.append(line)
        self.emit("log", line)

    def queue_list(self) -> list[dict]:
        # in the order they'd play if all were due now
        now = datetime.datetime.now()
        return sorted(self.queue.values(), key=lambda e: play_order(e, now))

    # commands in

    def fetch_now(self):
        self.fetch_wake.set()

    def skip(self):
        player.stop()

    def pause(self):
        self.paused = True
        player.pause()

    def resume(self):
        self.paused = False
        player.resume()

    def set_volume(self, percent: int):
        if player.muted:
            self.set_muted(False)  # a new volume is meant to be heard
        player.set_volume(percent)
        settings.save()  # remembered for the next run

    def set_muted(self, on: bool):
        player.set_muted(on)  # not saved, every run starts with sound
        self.emit("muted", on)

    def clear_queue(self):
        self.queue.clear()
        self.cut_in.clear()
        self.emit("queue", self.queue_list())

    def announce(self, train_no: str) -> bool:
        # cuts in: what's playing stops, this train plays once, then the one that
        # was cut short plays again from the start, then the queue as usual
        train = self.trains.get(train_no)
        if not train:
            return False
        key = f"{train_no}_now"
        ready = train["ann_file"] is not None
        self.queue[key] = {
            "key": key,
            "train_no": train_no,
            "name": train["name"],
            "stage": TYPE_NAMES[train["stage"]],  # queue entries carry the name
            "ann_file": train["ann_file"],
            "building": not ready,  # build_loop fills it in
            "priority": 0,  # before everything else
            "time": datetime.datetime.now(),
            "plays_left": 1,
            "gap": 0,
            "repeat": None,
            "age": None,
            "next_play": datetime.datetime.now(),
        }
        playing = self.now_playing["key"] if self.now_playing else None
        if not ready:
            playing = None  # it cuts in once it's made, what's playing carries on
        first = [key] + ([playing] if playing and playing != key else [])
        self.cut_in = first + [k for k in self.cut_in if k not in first]
        self.paused = False  # pressing play means play
        if playing:
            self.interrupted = playing
            player.stop()
        self.emit("queue", self.queue_list())
        return True

    def set_pf(self, train_no: str, pf: str):
        # a platform set by hand wins over etrain.info's until it's cleared
        pf = pf.strip()
        if pf:
            self.pf_overrides[train_no] = pf
            self.log(f"{train_no}: platform set to {pf}")
        elif self.pf_overrides.pop(train_no, None):
            self.log(f"{train_no}: platform back to etrain.info's")
        self.emit_board()
        self.fetch_now()  # announced with the new platform

    def set_time(self, train_no: str, which: str, text: str):
        # an expected arrival ("arr") or departure ("dep") set by hand wins over
        # etrain.info's until it's cleared or etrain.info's changes, the delay is
        # worked out from it and the timetable
        word = TIME_WORDS[which]
        overrides = self.time_overrides[which]
        text = text.strip()
        if not text:
            if overrides.pop(train_no, None):
                self.log(f"{train_no}: {word} back to etrain.info's")
                self.emit_board()
                self.fetch_now()
            return
        train = next((t for t in self.live if t["train_no"] == train_no), None)
        if train is None:
            self.log(f"{train_no}: not on the board")
            return
        field, _, sch_field = TIME_FIELDS[which]
        if train[field].lower().startswith(("source", "dest")):
            self.log(f"{train_no}: no {word} to set, it starts or ends here")
            return
        now = datetime.datetime.now()
        try:
            etrain_times = timing.parse_arrdep_time(train, now)
            arr_time, dep_time = timing.parse_arrdep_time(self.with_set(train), now)
        except Exception:
            self.log(f"{train_no}: can't read etrain.info's times, {word} not set")
            return
        # the day that puts it closest to etrain.info's time, past midnight is tomorrow
        near = etrain_times[0 if which == "arr" else 1]
        if near is None:
            try:
                near = timing.nearest_time(train[sch_field], now)
            except ValueError:
                near = now
        try:
            when = timing.nearest_time(text, near)
        except ValueError:
            self.log(f"{train_no}: {text} isn't a time, type it as HH:MM")
            return
        # arriving after it leaves leaves nothing to announce, so it isn't taken
        if which == "arr" and dep_time and when > dep_time.replace(second=0):
            self.log(
                f"{train_no}: arrival {when:%H:%M} is after the departure "
                f"{dep_time:%H:%M}, not set"
            )
            return
        if which == "dep" and arr_time and when < arr_time.replace(second=0):
            self.log(
                f"{train_no}: departure {when:%H:%M} is before the arrival "
                f"{arr_time:%H:%M}, not set"
            )
            return
        overrides[train_no] = (when, train[field])
        self.log(f"{train_no}: {word} set to {timing.clock_text(when, now)}")
        self.emit_board()
        self.fetch_now()  # announced with the new time

    def set_ignored(self, words: dict[str, bool]):
        self.apply_settings({"ignored_trains": words})

    def apply_settings(self, values: dict):
        # stage changes are for entries queued from now on, the queue keeps its own
        old = settings.current()
        settings.apply(values)
        settings.save()
        changed = settings.changed(old, settings.current())
        if not changed:
            return
        self.log(f"Settings changed: {', '.join(changed)}")
        if "ignored_trains" in changed or "fetch_every" in changed:
            self.fetch_now()  # and the next one is fetch_every after it
        if any(key in changed for key in settings.AUDIO_KEYS):
            self.rebuild_audio()

    def rebuild_audio(self):
        # build_loop makes it all again, the old audio plays until then
        self.log(f"Rebuilding audio for {len(self.trains)} trains…")
        for train in self.trains.values():
            train["coach_pos_file"] = None  # made with the old settings too
            self.build(train["no"])
        self.emit_board()
        self.emit("queue", self.queue_list())

    def set_station(self, stn_code: str, stn_name: str):
        self.stn_code = stn_code
        self.stn_name = stn_name
        self.stopped = False
        self.clear_station()
        self.log(f"Station changed to {stn_name} ({stn_code})")
        self.emit("stopped", False)
        self.emit("trains", self.trains)
        self.emit_board()
        self.emit("queue", self.queue_list())
        self.fetch_now()

    def stop(self):
        # nothing is fetched or played until set_station starts it again
        if self.stopped:
            return
        self.stopped = True
        self.clear_station()
        self.log(f"Announcements stopped at {self.stn_name} ({self.stn_code})")
        self.emit("stopped", True)
        self.emit("trains", self.trains)
        self.emit_board()
        self.emit("queue", self.queue_list())

    def clear_station(self):
        self.trains.clear()
        self.queue.clear()
        self.cut_in.clear()
        self.live.clear()
        self.pf_overrides.clear()
        for overrides in self.time_overrides.values():
            overrides.clear()
        self.via_codes.clear()  # via stations depend on where we are
        self.schedules.clear()
        self.coach_pos_hints.clear()
        self.to_build.clear()  # those trains are gone
        self.next_fetch = None  # the board waits for the first fetch again
        self.fetch_failed = False
        player.stop()

    # fetching

    async def run(self):
        await asyncio.gather(self.fetch_loop(), self.build_loop(), self.play_loop())

    async def fetch_loop(self):
        while True:
            self.fetch_wake.clear()
            if self.stopped:
                await self.fetch_wake.wait()  # set_station wakes it
                continue
            self.fetching = True
            self.emit("fetching", True)
            try:
                await self.fetch()
                self.fetch_failed = False
            except Exception as e:
                self.fetch_failed = True
                self.log(f"Fetch failed: {e}")
                traceback.print_exc()
            self.fetching = False
            self.next_fetch = datetime.datetime.now() + datetime.timedelta(
                seconds=settings.FETCH_EVERY
            )
            if self.stopped:
                self.next_fetch = None  # stopped while fetching
            self.emit("fetching", False)
            try:
                await asyncio.wait_for(self.fetch_wake.wait(), settings.FETCH_EVERY)
            except TimeoutError:
                pass

    async def fetch(self):
        stn_code = self.stn_code
        now = datetime.datetime.now()
        self.log(f"Fetching trains for {self.stn_name}")
        # closed before build_loop opens its own, which then starts with the
        # session cookie a captcha here got
        etrain = ETrainAPIAsync(captcha_resolver=self.captcha_resolver)
        async with etrain, self.etrain_lock:
            live = await etrain.get_live_station(stn_code, self.stn_name, BOARD_CONFIG)
        if stn_code != self.stn_code or self.stopped:
            return  # station changed or stopped while fetching, these are stale
        self.live = [t for t in live if not settings.ignored(t["train_name"])]
        on_board = {train["train_no"] for train in self.live}
        for train_no in list(self.pf_overrides):
            if train_no not in on_board:
                del self.pf_overrides[train_no]  # it left, so does its platform
        self.drop_stale_times(now)

        seen = set()
        for train in self.live:
            train = self.with_set(train)
            if not train["tt_pf"] or train["tt_pf"].startswith("-"):
                continue  # no platform yet, nothing to announce
            ann_type = timing.choose_msg(train, cur_time=now)
            if not ann_type:
                continue
            seen.add(train["train_no"])
            try:
                self.update_train(train, ann_type, now)
            except Exception as e:
                self.log(f"Failed to queue {train['train_no']}: {e}")
                traceback.print_exc()

        # trains that left, or have nothing to announce any more
        for train_no in list(self.trains):
            if train_no not in seen:
                self.drop_train(train_no)
        self.emit("trains", self.trains)
        self.emit_board()
        self.emit("queue", self.queue_list())

    def drop_stale_times(self, now: datetime.datetime):
        # times set by hand go with the train, or when etrain.info has a new one
        on_board = {train["train_no"]: train for train in self.live}
        for which, overrides in self.time_overrides.items():
            field = TIME_FIELDS[which][0]
            for train_no, (_, seen) in list(overrides.items()):
                train = on_board.get(train_no)
                if train is None:
                    del overrides[train_no]
                elif train[field] != seen:
                    del overrides[train_no]
                    self.log(
                        f"{train_no}: etrain.info has a new {TIME_WORDS[which]}, "
                        "the one set by hand is cleared"
                    )
        # etrain.info moving the other time past one set by hand would leave
        # nothing to announce, so its own times win again
        set_by_hand = set(self.time_overrides["arr"]) | set(self.time_overrides["dep"])
        for train_no in set_by_hand:
            try:
                arr_time, dep_time = timing.parse_arrdep_time(
                    self.with_set(on_board[train_no]), now
                )
            except Exception:
                continue
            if arr_time and dep_time and arr_time > dep_time:
                for overrides in self.time_overrides.values():
                    overrides.pop(train_no, None)
                self.log(
                    f"{train_no}: times set by hand clash with etrain.info's, cleared"
                )

    def with_set(self, train: dict) -> dict:
        # the platform and expected times set by hand over etrain.info's, the
        # delay worked out again from a time set by hand
        train_no = train["train_no"]
        changes = {}
        pf = self.pf_overrides.get(train_no)
        if pf:
            changes["tt_pf"] = pf
        for which, (field, delay_field, sch_field) in TIME_FIELDS.items():
            if train_no not in self.time_overrides[which]:
                continue
            when = self.time_overrides[which][train_no][0]
            changes[field] = timing.board_time_text(when)
            delay = timing.delay_since(when, train[sch_field])
            if delay:
                changes[delay_field] = delay  # no timetable time, etrain.info's stays
        return train | changes if changes else train

    def board_row(self, train: dict, now: datetime.datetime) -> dict:
        train = self.with_set(train)
        try:
            arr_time, dep_time = timing.parse_arrdep_time(train, now)
        except Exception:
            arr_time = dep_time = None  # a time etrain.info wrote some new way
        announced = self.trains.get(train["train_no"])
        return {
            "no": train["train_no"],
            "name": train["train_name"],
            "src": train["src"],
            "dest": train["dest"],
            "pf": train["tt_pf"],
            "pf_set": train["train_no"] in self.pf_overrides,  # set by hand
            "sch_arr": train["tt_arr"],  # "HH:MM", "--" where it starts
            "sch_dep": train["tt_dept"],  # "HH:MM", "--" where it ends
            "exp_arr": arr_time,  # None where it starts
            "exp_dep": dep_time,  # None where it ends
            "arr_set": train["train_no"] in self.time_overrides["arr"],  # by hand
            "dep_set": train["train_no"] in self.time_overrides["dep"],
            "arr_delay": train["exp_arr_delay"],  # "RT" or "HH:MM" late
            "dep_delay": train["exp_dept_delay"],
            "stage": TYPE_NAMES[announced["stage"]] if announced else None,
            "building": announced["building"] if announced else False,
        }

    def emit_board(self):
        now = datetime.datetime.now()
        self.board = [self.board_row(train, now) for train in self.live]
        self.emit("board", self.board)

    def update_train(self, train, ann_type: int, now):
        # queued straight away, build_loop makes the audio after
        train_no = train["train_no"]
        arr_time, dep_time = timing.parse_arrdep_time(train, now)
        delay_said = timing.says_delay(arr_time, now)
        details = ann_details(train, arr_time, dep_time, delay_said)
        old = self.trains.get(train_no)
        if old and old["stage"] == ann_type and old["details"] == details:
            return  # nothing changed, nothing to say

        same_stage = old and old["stage"] == ann_type
        self.trains[train_no] = {
            "no": train_no,
            "name": train["train_name"],
            "pf": train["tt_pf"],
            "stage": ann_type,
            "time": timing.choose_priority_time(train, now),
            # same stage, the old audio plays until the new one is made
            "ann_file": old["ann_file"] if same_stage else None,
            "coach_pos_file": old["coach_pos_file"] if old else None,
            "details": details,
            "live": train,  # what build_loop makes the audio from
            "times": (arr_time, dep_time),
            "delay_said": delay_said,  # as of this fetch, so the build matches details
            "building": True,
        }
        stage = TYPE_NAMES[ann_type]
        if same_stage:
            # the platform or time moved, later plays say the new one
            if train_no in self.queue:
                self.queue[train_no]["time"] = self.trains[train_no]["time"]
            self.log(f"{train_no} {train['train_name']}: details changed")
        else:
            self.log(f"{train_no} {train['train_name']}: {stage}")
            self.add_to_queue(train_no, train_no, train["train_name"], stage, None)
            if stage in COACH_POS_STAGES:
                # same key, so each of these stages plays it again instead of adding one
                self.add_to_queue(
                    f"{train_no}_coach_pos",
                    train_no,
                    train["train_name"],
                    "coach_pos",
                    self.trains[train_no]["coach_pos_file"],
                )
        self.build(train_no)

    # building

    def build(self, train_no: str):
        # what build_loop will make, the spinners show these until it has
        train = self.trains[train_no]
        train["building"] = True
        stages = (TYPE_NAMES[train["stage"]], "coach_pos")
        for entry in self.queue.values():
            if entry["train_no"] == train_no and entry["stage"] in stages:
                entry["building"] = True
        self.to_build.add(train_no)
        self.build_wake.set()

    async def build_loop(self):
        while True:
            await self.build_wake.wait()
            self.build_wake.clear()
            if not self.to_build:
                continue
            async with ETrainAPIAsync(captcha_resolver=self.captcha_resolver) as etrain:
                while self.to_build:
                    train_no = self.next_build()
                    self.to_build.discard(train_no)
                    await self.build_train(etrain, train_no)

    def next_build(self) -> str:
        # the one that plays first is made first
        order = {}
        for i, entry in enumerate(self.queue_list()):
            order.setdefault(entry["train_no"], i)
        return min(self.to_build, key=lambda train_no: order.get(train_no, len(order)))

    async def build_train(self, etrain, train_no: str):
        train = self.trains.get(train_no)
        if not train:
            return  # dropped, or the station changed
        live = train["live"]
        stage = TYPE_NAMES[train["stage"]]
        coach_pos = self.queue.get(f"{train_no}_coach_pos")
        try:
            via = await self.via_stations(etrain, live)
            # the schedule teaches names.py station codes the name may use, "SMVB"
            details = ann_details(live, *train["times"], train["delay_said"])
            self.log_unknown_words(live["train_name"])
            ann_type = timing.ann_type_for(train["stage"], live, train["delay_said"])
            ann_file = await build.build_announcement(
                train_no, train["name"], ann_type, details | {"via": via}
            )
        except Exception as e:
            self.log(f"Failed to build {train_no}: {e}")
            traceback.print_exc()
            if self.trains.get(train_no) is train:
                train["details"] = None  # matches nothing, the next fetch tries again
                train["building"] = train["ann_file"] is None  # waits for that one
                for entry in self.queue.values():
                    if entry["train_no"] == train_no and entry["ann_file"]:
                        entry["building"] = False  # its old audio plays meanwhile
                self.emit_board()
                self.emit("queue", self.queue_list())
            return
        coach_pos_file = None
        if coach_pos and coach_pos["building"]:
            try:
                coach_pos_file = await self.coach_pos_file(etrain, train)
            except Exception as e:
                self.log(f"{train_no}: coach position failed: {e}")
        if self.trains.get(train_no) is not train:
            return  # a fetch changed or dropped it meanwhile, it's made again

        train["details"] = details
        train["ann_file"] = ann_file
        train["coach_pos_file"] = coach_pos_file or train["coach_pos_file"]
        train["building"] = False
        for key, entry in list(self.queue.items()):
            if entry["train_no"] != train_no or not entry["building"]:
                continue
            if entry["stage"] == stage:
                entry["ann_file"] = ann_file
            elif entry["stage"] == "coach_pos" and coach_pos_file:
                entry["ann_file"] = coach_pos_file
            elif entry["stage"] == "coach_pos" and not entry["ann_file"]:
                del self.queue[key]  # no coach positions, nothing to say
                continue
            entry["building"] = False
        self.emit_board()
        self.emit("queue", self.queue_list())

    def log_unknown_words(self, train_name: str):
        # once a run, a SPOKEN_NAMES or TRAIN_WORDS entry in names.py fixes them
        for word in names.unknown_words(train_name):
            if word not in self.unknown_words:
                self.unknown_words[word] = train_name
                self.log(f"Unknown word in train name {train_name}: {word}, said as is")

    async def train_schedule(self, etrain, train) -> list[dict]:
        # a train's schedule doesn't change, so it's fetched once per train
        train_no = train["train_no"]
        if train_no not in self.schedules:
            async with self.etrain_lock:
                schedule = await etrain.get_train_schedule(
                    train_no, train["train_name"].replace(" ", "-")
                )
            if not schedule:
                return []  # try again next time
            self.schedules[train_no] = schedule
        return self.schedules[train_no]

    async def via_stations(self, etrain, train) -> list[str]:
        train_no = train["train_no"]
        if train_no not in self.via_codes:
            schedule = await self.train_schedule(etrain, train)
            if not schedule:
                return []  # try again on the next build
            names.update_station_map_with(schedule)
            self.via_codes[train_no] = names.build_via_stations(schedule, self.stn_code)
        return [names.spoken_station(code) for code in self.via_codes[train_no]]

    # details

    async def train_details(self, train_no: str) -> dict | None:
        # where a train on the board is and its schedule, see merge_details,
        # None when it can't be had, the log says why
        train = next((t for t in self.live if t["train_no"] == train_no), None)
        if not train:
            self.log(f"{train_no}: not on the board any more")
            return None
        if not train["start_date"]:
            self.log(f"{train_no}: the board doesn't say which day it started")
            return None
        try:
            async with ETrainAPIAsync(captcha_resolver=self.captcha_resolver) as etrain:
                schedule = await self.train_schedule(etrain, train)
                async with self.etrain_lock:
                    status = await etrain.get_running_status(
                        train_no,
                        train["train_name"].replace(" ", "-"),
                        train["start_date"],
                        train["start_stn"] or train["src"],
                    )
        except Exception as e:
            self.log(f"{train_no}: running status failed: {e}")
            traceback.print_exc()
            return None
        return merge_details(train, schedule, status)

    async def coach_pos_file(self, etrain, train: dict):
        # the coaches don't change while it's here, so they're fetched once and
        # the audio made once, a stage after the first reuses it
        if train["coach_pos_file"]:
            return train["coach_pos_file"]
        train_no = train["no"]
        if train_no not in self.coach_pos_hints:
            async with self.etrain_lock:
                self.coach_pos_hints[train_no] = await build.fetch_coach_pos(
                    etrain, train_no, train["name"]
                )
        return await build.build_coach_pos(
            train_no, train["name"], self.coach_pos_hints[train_no]
        )

    def drop_train(self, train_no: str):
        self.trains.pop(train_no, None)
        self.coach_pos_hints.pop(train_no, None)
        self.to_build.discard(train_no)
        for key in [key for key, e in self.queue.items() if e["train_no"] == train_no]:
            del self.queue[key]
        self.log(f"{train_no}: nothing more to announce")

    # queue and playback

    def add_to_queue(self, key: str, train_no: str, name: str, stage: str, ann_file):
        settings = STAGES[stage]
        train = self.trains.get(train_no)
        self.queue[key] = {
            "key": key,
            "train_no": train_no,
            "name": name,
            "stage": stage,
            "ann_file": ann_file,
            "building": ann_file is None,  # build_loop fills it in
            "priority": settings["priority"],
            "time": train["time"] if train else datetime.datetime.now(),
            "plays_left": settings["plays"],
            "gap": settings["gap"],
            "repeat": settings["repeat"],
            "age": settings.get("age"),
            "next_play": datetime.datetime.now(),
        }
        self.emit("queue", self.queue_list())

    def next_entry(self) -> dict | None:
        # entries with no audio yet wait for build_loop, the rest go on without them
        self.cut_in = [key for key in self.cut_in if key in self.queue]
        for key in self.cut_in:
            if self.queue[key]["ann_file"]:
                return self.queue[key]  # gaps don't hold these back
        now = datetime.datetime.now()
        ready = [
            e for e in self.queue.values() if e["next_play"] <= now and e["ann_file"]
        ]
        if not ready:
            return None
        return min(ready, key=lambda e: play_order(e, now))

    def played(self, entry: dict):
        if self.queue.get(entry["key"]) is not entry:
            return  # replaced or dropped while it was playing
        now = datetime.datetime.now()
        entry["plays_left"] -= 1
        if entry["plays_left"] > 0:
            entry["next_play"] = now + datetime.timedelta(seconds=entry["gap"])
        elif entry["repeat"]:
            entry["plays_left"] = STAGES[entry["stage"]]["plays"]
            entry["next_play"] = now + datetime.timedelta(seconds=entry["repeat"])
        else:
            del self.queue[entry["key"]]

    async def play_loop(self):
        while True:
            entry = None if self.paused or self.stopped else self.next_entry()
            if entry is None:
                await asyncio.sleep(0.5)
                continue
            if entry["key"] in self.cut_in:
                self.cut_in.remove(entry["key"])
            try:
                seg = await asyncio.to_thread(vox.load_audio, entry["ann_file"])
            except Exception as e:
                self.log(f"Can't load {entry['ann_file']}: {e}")
                self.queue.pop(entry["key"], None)
                continue
            self.now_playing = entry | {
                "seconds": len(seg) / 1000,
                "text": build.ann_texts.get(entry["ann_file"].name, ""),
            }
            self.emit("now_playing", self.now_playing)
            await player.play(seg)  # a skip counts as played
            self.now_playing = None
            self.emit("now_playing", None)
            if self.interrupted == entry["key"]:
                self.interrupted = None  # cut short by announce, plays again
            else:
                self.played(entry)
            self.emit("queue", self.queue_list())
