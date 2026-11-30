import asyncio
import collections
import datetime
import traceback

from etrainlib._async import ETrainAPIAsync
from etrainlib.constants import ETrainArrivalDepartureConfig

from . import build, names, player, settings, timing, vox
from .build import TYPE_NAMES, TYPES
from .stages import STAGES

FETCH_EVERY = 70  # seconds between fetches, 1 minute 10 seconds
COACH_POS_STAGES = {TYPES["arrival"], TYPES["departure"]}
# the whole board, which trains to leave out is up to settings.IGNORED_TRAINS
BOARD_CONFIG = ETrainArrivalDepartureConfig(
    exclude_memu=False,
    exclude_local=False,
    exclude_fast_emu=False,
    exclude_parcel_services=False,
    limit=None,  # type: ignore
)


class Engine:
    # fetches trains, builds their announcements and plays them, frontends
    # (console, Qt) send commands in and listen to events coming out:
    # "log" (str), "trains" (dict), "board" (list), "queue" (list),
    # "now_playing" (entry or None), "fetching" (bool)

    def __init__(self, stn_code: str, stn_name: str, captcha_resolver):
        self.stn_code = stn_code
        self.stn_name = stn_name
        self.captcha_resolver = captcha_resolver
        self.listeners = []  # fn(kind, data)
        self.trains: dict[str, dict] = {}  # train no -> what was last announced
        self.live: list[dict] = []  # the board as etrain.info gave it, ignored left out
        self.board: list[dict] = []  # every train on the board, see board_row
        self.pf_overrides: dict[str, str] = {}  # train no -> platform set by hand
        self.queue: dict[str, dict] = {}  # key -> entry, one per train
        self.via_codes: dict[str, list[str]] = {}  # train no -> via station codes
        self.logs = collections.deque(maxlen=200)
        self.paused = False
        self.now_playing: dict | None = None
        self.cut_in: list[str] = []  # queue keys that play before anything else
        self.interrupted: str | None = None  # key cut short by announce, plays again
        self.fetching = False
        self.next_fetch: datetime.datetime | None = None  # None until the first fetch
        self.fetch_wake = asyncio.Event()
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
        return sorted(self.queue.values(), key=lambda e: (e["priority"], e["time"]))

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
        player.set_volume(percent)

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
        self.queue[key] = {
            "key": key,
            "train_no": train_no,
            "name": train["name"],
            "stage": TYPE_NAMES[train["stage"]],  # queue entries carry the name
            "ann_file": train["ann_file"],
            "priority": 0,  # before everything else
            "time": datetime.datetime.now(),
            "plays_left": 1,
            "gap": 0,
            "repeat": None,
            "next_play": datetime.datetime.now(),
        }
        playing = self.now_playing["key"] if self.now_playing else None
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

    def set_ignored(self, words: dict[str, bool]):
        settings.IGNORED_TRAINS.clear()
        settings.IGNORED_TRAINS.update(words)
        settings.save()
        self.log("Ignored trains changed")
        self.fetch_now()

    def set_station(self, stn_code: str, stn_name: str):
        self.stn_code = stn_code
        self.stn_name = stn_name
        self.trains.clear()
        self.queue.clear()
        self.cut_in.clear()
        self.live.clear()
        self.pf_overrides.clear()
        self.via_codes.clear()  # via stations depend on where we are
        player.stop()
        self.log(f"Station changed to {stn_name} ({stn_code})")
        self.emit("trains", self.trains)
        self.emit_board()
        self.emit("queue", self.queue_list())
        self.fetch_now()

    # fetching

    async def run(self):
        await asyncio.gather(self.fetch_loop(), self.play_loop())

    async def fetch_loop(self):
        while True:
            self.fetch_wake.clear()
            self.fetching = True
            self.emit("fetching", True)
            try:
                await self.fetch()
            except Exception as e:
                self.log(f"Fetch failed: {e}")
                traceback.print_exc()
            self.fetching = False
            self.next_fetch = datetime.datetime.now() + datetime.timedelta(
                seconds=FETCH_EVERY
            )
            self.emit("fetching", False)
            try:
                await asyncio.wait_for(self.fetch_wake.wait(), FETCH_EVERY)
            except TimeoutError:
                pass

    async def fetch(self):
        stn_code = self.stn_code
        now = datetime.datetime.now()
        self.log(f"Fetching trains for {self.stn_name}")
        async with ETrainAPIAsync(captcha_resolver=self.captcha_resolver) as etrain:
            live = await etrain.get_live_station(stn_code, self.stn_name, BOARD_CONFIG)
            if stn_code != self.stn_code:
                return  # station changed while fetching, these are stale
            self.live = [t for t in live if not settings.ignored(t["train_name"])]
            on_board = {train["train_no"] for train in self.live}
            for train_no in list(self.pf_overrides):
                if train_no not in on_board:
                    del self.pf_overrides[train_no]  # it left, so does its platform
            self.emit_board()  # shown now, the announcements take a while

            seen = set()
            for train in self.live:
                if stn_code != self.stn_code:
                    return
                train = self.with_pf(train)
                if not train["tt_pf"] or train["tt_pf"].startswith("-"):
                    continue  # no platform yet, nothing to announce
                ann_type = timing.choose_msg(train, cur_time=now)
                if not ann_type:
                    continue
                seen.add(train["train_no"])
                try:
                    await self.update_train(etrain, train, ann_type, now)
                except Exception as e:
                    self.log(f"Failed to build {train['train_no']}: {e}")
                    traceback.print_exc()
                self.emit_board()  # its stage shows up as soon as it's built

        if stn_code != self.stn_code:
            return
        # trains that left, or have nothing to announce any more
        for train_no in list(self.trains):
            if train_no not in seen:
                self.drop_train(train_no)
        self.emit("trains", self.trains)
        self.emit_board()
        self.emit("queue", self.queue_list())

    def with_pf(self, train: dict) -> dict:
        pf = self.pf_overrides.get(train["train_no"])
        return train | {"tt_pf": pf} if pf else train

    def board_row(self, train: dict, now: datetime.datetime) -> dict:
        train = self.with_pf(train)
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
            "arr_delay": train["exp_arr_delay"],  # "RT" or "HH:MM" late
            "dep_delay": train["exp_dept_delay"],
            "stage": TYPE_NAMES[announced["stage"]] if announced else None,
        }

    def emit_board(self):
        now = datetime.datetime.now()
        self.board = [self.board_row(train, now) for train in self.live]
        self.emit("board", self.board)

    async def update_train(self, etrain, train, ann_type: int, now):
        train_no = train["train_no"]
        arr_time, dep_time = timing.parse_arrdep_time(train, now)
        details = names.build_train_metadata(train, arr_time, dep_time)["train"]
        old = self.trains.get(train_no)
        if old and old["stage"] == ann_type and old["details"] == details:
            return  # nothing changed, nothing to say

        train_info = {"train": details | {"via": await self.via_stations(etrain, train)}}
        ann_file = await build.build_announcement(
            train_no, train["train_name"], ann_type, train_info["train"]
        )
        priority_time = timing.choose_priority_time(train, now)
        self.trains[train_no] = {
            "no": train_no,
            "name": train["train_name"],
            "pf": train["tt_pf"],
            "stage": ann_type,
            "time": priority_time,
            "ann_file": ann_file,
            "details": details,
        }

        if old and old["stage"] == ann_type:
            # same stage, but the platform or time moved, later plays say the new one
            if train_no in self.queue:
                self.queue[train_no]["ann_file"] = ann_file
                self.queue[train_no]["time"] = priority_time
            self.log(f"{train_no} {train['train_name']}: details changed, audio rebuilt")
            return

        self.log(f"{train_no} {train['train_name']}: {TYPE_NAMES[ann_type]}")
        self.add_to_queue(
            train_no, train_no, train["train_name"], TYPE_NAMES[ann_type], ann_file
        )
        if ann_type in COACH_POS_STAGES:
            try:
                coach_pos_file = await build.coach_pos_main(
                    train_no,
                    train["train_name"],
                    captcha_resolver=self.captcha_resolver,
                )
            except Exception as e:
                self.log(f"{train_no}: coach position failed: {e}")
                return
            self.add_to_queue(
                f"{train_no}_coach_pos",
                train_no,
                train["train_name"],
                "coach_pos",
                coach_pos_file,
            )

    async def via_stations(self, etrain, train) -> list[str]:
        # a train's schedule doesn't change, so it's fetched once per train
        train_no = train["train_no"]
        if train_no not in self.via_codes:
            schedule = await etrain.get_train_schedule(
                train_no, train["train_name"].replace(" ", "-")
            )
            if not schedule:
                return []  # try again on the next build
            names.update_station_map_with(schedule)
            self.via_codes[train_no] = names.build_via_stations(schedule, self.stn_code)
        return [names.spoken_station(code) for code in self.via_codes[train_no]]

    def drop_train(self, train_no: str):
        self.trains.pop(train_no, None)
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
            "priority": settings["priority"],
            "time": train["time"] if train else datetime.datetime.now(),
            "plays_left": settings["plays"],
            "gap": settings["gap"],
            "repeat": settings["repeat"],
            "next_play": datetime.datetime.now(),
        }
        self.emit("queue", self.queue_list())

    def next_entry(self) -> dict | None:
        self.cut_in = [key for key in self.cut_in if key in self.queue]
        if self.cut_in:
            return self.queue[self.cut_in[0]]  # gaps don't hold these back
        now = datetime.datetime.now()
        ready = [e for e in self.queue.values() if e["next_play"] <= now]
        if not ready:
            return None
        return min(ready, key=lambda e: (e["priority"], e["time"]))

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
            entry = None if self.paused else self.next_entry()
            if entry is None:
                await asyncio.sleep(0.5)
                continue
            if self.cut_in and self.cut_in[0] == entry["key"]:
                self.cut_in.pop(0)
            try:
                seg = await asyncio.to_thread(vox.load_audio, entry["ann_file"])
            except Exception as e:
                self.log(f"Can't load {entry['ann_file']}: {e}")
                self.queue.pop(entry["key"], None)
                continue
            self.now_playing = entry | {"seconds": len(seg) / 1000}
            self.emit("now_playing", self.now_playing)
            await player.play(seg)  # a skip counts as played
            self.now_playing = None
            self.emit("now_playing", None)
            if self.interrupted == entry["key"]:
                self.interrupted = None  # cut short by announce, plays again
            else:
                self.played(entry)
            self.emit("queue", self.queue_list())
