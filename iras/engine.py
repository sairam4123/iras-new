import asyncio
import collections
import datetime
import traceback

from etrainlib._async import ETrainAPIAsync

from . import build, names, player, timing, vox
from .build import TYPE_NAMES, TYPES
from .stages import STAGES

FETCH_EVERY = 70  # seconds between fetches, 1 minute 10 seconds
COACH_POS_STAGES = {TYPES["arrival"], TYPES["departure"]}


class Engine:
    # fetches trains, builds their announcements and plays them, frontends
    # (console, Qt) send commands in and listen to events coming out:
    # "log" (str), "trains" (dict), "queue" (list), "now_playing" (entry or None),
    # "fetching" (bool)

    def __init__(self, stn_code: str, stn_name: str, captcha_resolver):
        self.stn_code = stn_code
        self.stn_name = stn_name
        self.captcha_resolver = captcha_resolver
        self.listeners = []  # fn(kind, data)
        self.trains: dict[str, dict] = {}  # train no -> what was last announced
        self.queue: dict[str, dict] = {}  # key -> entry, one per train
        self.via_codes: dict[str, list[str]] = {}  # train no -> via station codes
        self.logs = collections.deque(maxlen=200)
        self.paused = False
        self.now_playing: dict | None = None
        self.fetching = False
        self.next_fetch: datetime.datetime | None = None  # None until the first fetch
        self.fetch_wake = asyncio.Event()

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
        self.emit("queue", self.queue_list())

    def announce(self, train_no: str) -> bool:
        # play a train's current announcement next, once
        train = self.trains.get(train_no)
        if not train:
            return False
        self.queue[f"{train_no}_now"] = {
            "key": f"{train_no}_now",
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
        self.emit("queue", self.queue_list())
        return True

    def set_station(self, stn_code: str, stn_name: str):
        self.stn_code = stn_code
        self.stn_name = stn_name
        self.trains.clear()
        self.queue.clear()
        self.via_codes.clear()  # via stations depend on where we are
        player.stop()
        self.log(f"Station changed to {stn_name} ({stn_code})")
        self.emit("trains", self.trains)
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
            live = await etrain.get_live_station(stn_code, self.stn_name)
            seen = set()
            for train in live:
                if stn_code != self.stn_code:
                    return  # station changed while fetching, these are stale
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

        if stn_code != self.stn_code:
            return
        # trains that left, or have nothing to announce any more
        for train_no in list(self.trains):
            if train_no not in seen:
                self.drop_train(train_no)
        self.emit("trains", self.trains)
        self.emit("queue", self.queue_list())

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
            self.played(entry)
            self.emit("queue", self.queue_list())
