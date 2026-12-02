import asyncio
import datetime
import json
import shutil
import signal
import sys
import threading

import climage
from fuzzywuzzy import process

from autocomplete import autocomplete, read_key, terminal_keys
from iras import DATA, build, player, settings, timing, vox
from iras.engine import Engine, aged_priority
from iras.stages import STAGE_LABELS, STAGES

STATIONS_FILE = DATA / "stations.json"
PROMPT = "iras> "
CAPTCHA_PROMPT = "captcha> "
STATUS_EVERY = 0.5  # seconds between status line redraws

# status line columns, the meter takes whatever width is left over
NAME_MIN = 18
NAME_MAX = 30  # long names grow up to this before the meter gets the rest
METER_MIN = 10
FIXED_WIDTH = 58  # every column but the name and the meter steps, with gaps

STATE_COLOURS = {
    "PLAYING": "\x1b[32m",  # green
    "PAUSED": "\x1b[33m",  # yellow
    "IDLE": "\x1b[2m",  # dim
    "STOPPED": "\x1b[2m",
}

HELP = """Commands:
  trains              every train on the board, * = platform or time set by hand
  queue               what plays next
  skip                stop the current announcement
  pause / resume      hold and continue playback
  fetch               fetch trains now
  clear               empty the queue
  vol [0-100]         show or set the volume, setting it unmutes
  mute                switch the sound off, again to switch it back on
  announce <train>    play a train now, what was playing goes again after
  info <train>        where a train is and its schedule, >> marks where it is
  pf <train> [pf]     set a train's platform, leave it out to clear
  arr <train> [HH:MM] set a train's expected arrival, leave it out to clear
  dep <train> [HH:MM] set a train's expected departure, leave it out to clear
  ignore [word]       list ignored train words, or switch one on/off
  ignore remove <w>   forget an ignored word
  settings            every setting and its value
  set <name> <value>  change a setting and save it, names as settings lists them:
                        set fetch_every 60, set languages ta,en, set speed 1.2
                        set stage.arrival.plays 3, set stage.departure.repeat never
                        set stage.departure.age 600
                        set coach_pos arrival,departure, set chime.train.gain 4
  defaults            every setting back to its default (the volume stays)
  log [n]             last n log lines (20)
  station <name>      switch station, name or code, starts it if stopped
  stop / start        stop fetching and announcing, start this station again
  help               this
  quit                exit"""

stations: dict[str, dict] = {}
station_name_code: dict[str, str] = {}
info_task: asyncio.Task | None = None  # kept, so it isn't collected mid-fetch


class PromptOut:
    # stands in for sys.stdout and sys.stderr, keeps the prompt and what's typed
    # on the bottom line while everything printed scrolls above it

    def __init__(self, out):
        self.out = out
        self.lock = threading.RLock()  # printing, typing and the status line
        self.prompt = PROMPT
        self.typed = ""
        self.at_line_start = True  # False while a print is halfway through a line

    def write(self, text: str) -> int:
        with self.lock:
            if self.at_line_start:
                self.out.write("\r\x1b[2K")  # the prompt line makes way
            self.out.write(text)
            if text:
                self.at_line_start = text.endswith("\n")
            if self.at_line_start:
                self.out.write(self.prompt + self.typed)
            self.out.flush()
        return len(text)

    def flush(self):
        self.out.flush()

    def raw(self, text: str):
        # escape codes that don't move the prompt, like the status line
        with self.lock:
            self.out.write(text)
            self.out.flush()

    def redraw(self):
        with self.lock:
            if self.at_line_start:
                self.out.write("\r\x1b[2K" + self.prompt + self.typed)
                self.out.flush()

    def set_prompt(self, prompt: str):
        self.prompt = prompt
        self.redraw()

    def type(self, ch: str):
        with self.lock:
            self.typed += ch
            self.out.write(ch)
            self.out.flush()

    def backspace(self):
        with self.lock:
            if self.typed:
                self.typed = self.typed[:-1]
                self.out.write("\b \b")
                self.out.flush()

    def submit(self) -> str:
        # the typed line stays in the scrollback, a fresh prompt goes under it
        with self.lock:
            line, self.typed = self.typed, ""
            self.out.write("\n" + self.prompt)
            self.at_line_start = True
            self.out.flush()
        return line

    def __getattr__(self, name):
        return getattr(self.out, name)  # encoding, fileno, isatty...


# put in place of sys.stdout by main() once the status line is up
out = PromptOut(sys.stdout)

# the captcha waiting for the next line typed, if any
captcha_answer: asyncio.Future | None = None


async def console_captcha_resolver(
    sd: str, keys: list[str], error: str, file: str
) -> str:
    global captcha_answer
    image = climage.convert(
        file, width=80, is_unicode=True, is_truecolor=True, is_256color=False
    )
    print(image)
    print(f"{error}\nPossible keys are: {keys}\nType the key and press Enter.")
    captcha_answer = asyncio.get_running_loop().create_future()
    out.set_prompt(CAPTCHA_PROMPT)
    try:
        key = await captcha_answer
    finally:
        captcha_answer = None
        out.set_prompt(PROMPT)
    print(f"You selected: {key}")
    return key.strip()


def on_event(kind: str, data):
    if kind == "log":
        print(data)
    elif kind == "now_playing" and data:
        print(
            f"Now playing: {data['train_no']} {data['name']} [{data['stage']}]"
            f" ({data['seconds']:.1f} s)"
        )


def mmss(seconds: float) -> str:
    seconds = int(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}"


def status_text(engine: Engine) -> tuple[str, str]:
    # fixed columns, the meter takes the spare width and VOL sits at the edge:
    # PLAYING  12635  MS TPJ EXP          SHORTLY    PF 4   [=====-----]  0:06/0:12   VOL 80
    width = shutil.get_terminal_size().columns - 1
    vol = f"{'MUTED' if player.muted else 'VOL ' + str(player.volume):>7}"

    entry = engine.now_playing
    if entry:
        state = "PAUSED" if player.paused else "PLAYING"
        total = entry["seconds"]
        done = min(player.position() / 1000, total)
        name_width = min(NAME_MAX, max(NAME_MIN, len(entry["name"])))
        steps = width - FIXED_WIDTH - name_width
        if steps < METER_MIN:  # narrow terminal, the name gives way first
            name_width = max(6, name_width - (METER_MIN - steps))
            steps = max(METER_MIN, width - FIXED_WIDTH - name_width)
        filled = int(steps * done / total) if total else steps
        meter = "[" + "=" * filled + "-" * (steps - filled) + "]"
        stage = STAGE_LABELS.get(entry["stage"], entry["stage"].upper())
        pf = engine.trains.get(entry["train_no"], {}).get("pf", "")
        line = (
            f"{state:<7}  {entry['train_no']:<5}  "
            f"{entry['name'][:name_width]:<{name_width}}  {stage:<9}  "
            f"{'PF ' + pf if pf else '':<6} {meter}  "
            f"{mmss(done) + '/' + mmss(total):<9}  {vol}"
        )
        return state, line

    if engine.stopped:
        state, line = "STOPPED", "STOPPED  start to announce again"
    elif engine.paused:
        state, line = "PAUSED", "PAUSED   queue held"
    elif not engine.queue:
        state, line = "IDLE", "IDLE     queue empty"
    elif not any(e["ann_file"] for e in engine.queue.values()):
        state, line = "IDLE", "IDLE     making the announcements"
    else:
        ready = [e for e in engine.queue.values() if e["ann_file"]]
        nxt = min(ready, key=lambda e: (e["next_play"], e["priority"]))
        wait = max(0, (nxt["next_play"] - datetime.datetime.now()).total_seconds())
        state = "IDLE"
        line = f"IDLE     next   {nxt['train_no']} {nxt['name']}  in {mmss(wait)}"
    return state, line.ljust(width - len(vol)) + vol


# the last row of the terminal is kept for the status line, the prompt sits
# on the row above it and logs scroll above that


def setup_status(*_):
    rows = shutil.get_terminal_size().lines
    # scroll region above the last row, setting it moves the cursor home
    out.raw(f"\x1b[1;{rows - 1}r\x1b[{rows - 1};1H")
    out.redraw()


def draw_status(state: str, line: str):
    size = shutil.get_terminal_size()
    line = line[: size.columns - 1]
    # only the state word is coloured, it always starts the line
    line = STATE_COLOURS[state] + line[: len(state)] + "\x1b[0m" + line[len(state) :]
    # save cursor, draw on the last row, put the cursor back where typing was
    out.raw(f"\x1b7\x1b[{size.lines};1H\x1b[2K{line}\x1b8")


def reset_status():
    rows = shutil.get_terminal_size().lines
    out.raw(f"\x1b[r\x1b[{rows};1H\x1b[2K")


async def status_loop(engine: Engine):
    while True:
        try:
            draw_status(*status_text(engine))
        except Exception as e:
            print(f"Status line failed: {e}")
        await asyncio.sleep(STATUS_EVERY)


def read_lines(loop: asyncio.AbstractEventLoop, lines: asyncio.Queue):
    # typing is read key by key in its own thread: reading stdin through asyncio
    # makes print fail with BlockingIOError, and keeping the line here lets the
    # prompt be redrawn under new log lines without losing what was typed
    while True:
        key = read_key()
        if key == "enter":
            loop.call_soon_threadsafe(lines.put_nowait, out.submit())
        elif key == "backspace":
            out.backspace()
        elif key == "\x04" and not out.typed:  # Ctrl+D on an empty line
            loop.call_soon_threadsafe(lines.put_nowait, None)
            return
        elif len(key) == 1 and key.isprintable():
            out.type(key)


def find_station(text: str) -> tuple[str, str] | None:
    # name or code, close enough is fine, like the autocomplete at startup
    match = process.extractOne(text.upper(), station_name_code.keys())
    if not match:
        return None
    stn_code = station_name_code[match[0]]
    return stn_code, stations[stn_code]["name"]


def show_trains(engine: Engine):
    if not engine.board:
        print("No trains on the board.")
        return
    # 12635  VAIGAI EXPRESS        MS → MDU    PF 5*  arr 18:05 / 18:05  dep ...
    now = datetime.datetime.now()
    for row in engine.board:
        sch_arr = row["sch_arr"] if row["sch_arr"] != "--" else "–"
        sch_dep = row["sch_dep"] if row["sch_dep"] != "--" else "–"
        pf = row["pf"] + ("*" if row["pf_set"] else "")
        exp_arr = timing.clock_text(row["exp_arr"], now)
        exp_arr += "*" if row["arr_set"] else ""
        exp_dep = timing.clock_text(row["exp_dep"], now)
        exp_dep += "*" if row["dep_set"] else ""
        stage = STAGE_LABELS.get(row["stage"], "") if row["stage"] else ""
        if row["building"]:
            stage += " (making)"  # its announcement isn't ready yet
        print(
            f"{row['no']:>6}  {row['name'][:24]:<24} "
            f"{row['src'] + ' → ' + row['dest']:<12} PF {pf:<4} "
            f"arr {sch_arr:>5} / {exp_arr:<6} "
            f"dep {sch_dep:>5} / {exp_dep:<6} "
            f"{timing.board_delay(row):<16} {stage}"
        )


def show_ignored():
    words = [
        f"{word} {'on' if on else 'off'}"
        for word, on in settings.IGNORED_TRAINS.items()
    ]
    print("Ignored train words: " + (", ".join(words) or "none"))


def ignore_command(engine: Engine, arg: str):
    words = dict(settings.IGNORED_TRAINS)
    action, _, word = arg.upper().partition(" ")
    if not arg:
        show_ignored()
        return
    if action == "REMOVE":
        if words.pop(word.strip(), None) is None:
            print(f"{word.strip()} isn't in the list.")
            return
    else:
        word = arg.upper().strip()
        words[word] = not words.get(word, False)  # a new word starts ignored
    engine.set_ignored(words)
    show_ignored()


def show_settings():
    values = settings.current()
    print(f"fetch_every       {values['fetch_every']} s")
    print(f"languages         {','.join(values['languages'])}")
    print(f"lang_gap          {values['lang_gap']} ms")
    print(f"speed             {values['speed']}")
    print(f"coach_pos         {','.join(values['coach_pos_stages']) or 'none'}")
    for kind, (file, times, gain) in values["intros"].items():
        print(f"chime.{kind:<11} file {file}, times {times}, gain {gain} dB")
    print(f"{'stage':<24}priority  plays  gap  repeat  age")
    for name, stage in values["stages"].items():
        print(
            f"  {name:<22}{stage['priority']:>8}  {stage['plays']:>5}  "
            f"{stage['gap']:>3}  {stage['repeat'] or 'never':>6}  "
            f"{stage.get('age') or 'never'}"
        )
    print(f"chime files: {', '.join(build.intro_sound_files())}")
    show_ignored()


def set_value(values: dict, name: str, text: str):
    # changes values in place, ValueError says what's wrong
    parts = name.split(".")
    if name in ("fetch_every", "lang_gap"):
        value = int(text)
        if value < (10 if name == "fetch_every" else 0):
            raise ValueError(f"{name} is too small")
        values[name] = value
    elif name == "speed":
        value = float(text)
        if not 1 <= value <= 2:
            raise ValueError("speed goes from 1 to 2")
        values[name] = value
    elif name == "languages":
        langs = [lang.strip() for lang in text.split(",") if lang.strip()]
        if not langs or any(lang not in vox.LANGS for lang in langs):
            raise ValueError(f"languages are some of {','.join(vox.LANGS)}")
        values[name] = langs
    elif name == "coach_pos":
        names = [stage.strip() for stage in text.split(",") if stage.strip()]
        if any(stage not in STAGES or stage == "coach_pos" for stage in names):
            raise ValueError("coach_pos takes stage names, see settings")
        values["coach_pos_stages"] = names
    elif len(parts) == 3 and parts[0] == "stage":
        _, stage, field = parts
        fields = ("priority", "plays", "gap", "repeat", "age")
        if stage not in values["stages"] or field not in fields:
            raise ValueError("stage.<name>.<priority|plays|gap|repeat|age>")
        if field in ("repeat", "age") and text in ("never", "none", "0"):
            values["stages"][stage][field] = None
        else:
            values["stages"][stage][field] = int(text)
    elif len(parts) == 3 and parts[0] == "chime":
        _, kind, field = parts
        if kind not in values["intros"] or field not in ("file", "times", "gain"):
            raise ValueError("chime.<train|coach_pos>.<file|times|gain>")
        if field == "file":
            if text not in build.intro_sound_files():
                raise ValueError(f"no chime called {text}, see settings")
            values["intros"][kind][0] = text
        else:
            values["intros"][kind][1 if field == "times" else 2] = int(text)
    else:
        raise ValueError(f"no setting called {name}, see settings")


def set_command(engine: Engine, arg: str):
    name, _, text = arg.partition(" ")
    if not text.strip():
        print("Usage: set <name> <value>, see settings for the names")
        return
    values = settings.current()
    try:
        set_value(values, name, text.strip())
    except ValueError as e:
        print(f"Can't set {name}: {e}")
        return
    engine.apply_settings(values)


def show_queue(engine: Engine):
    if not engine.queue:
        print("Queue is empty.")
        return
    now = datetime.datetime.now()
    for entry in engine.queue_list():
        wait = max(0, int((entry["next_play"] - now).total_seconds()))
        repeat = f", again every {entry['repeat']} s" if entry["repeat"] else ""
        priority = f"priority {entry['priority']}"
        aged = aged_priority(entry, now)
        if aged != entry["priority"]:
            priority = f"priority {aged} ({entry['priority']})"  # waited, moved up
        next_in = f"next in {wait} s"
        if entry["building"]:
            next_in = "making the announcement"  # build_loop hasn't got to it yet
        print(
            f"{entry['train_no']:>6}  {entry['name']:<32} {entry['stage']:<22}"
            f" {priority}, {entry['plays_left']} left, {next_in}{repeat}"
        )


def show_details(details: dict):
    # 12441  RAJDHANI EXP
    #  >>  10  NEW DELHI   PF 15  arr 10:30 (Day 2) / 13:20  dep – / –  2 h 50 min late
    print(f"{details['no']}  {details['name']}")
    print(details["banner"] or "No running status for this train.")
    now = datetime.datetime.now()
    start = details["start"]
    for stop in details["stops"]:
        here = next((stn for stn in stop["gap"] if stn["here"]), None)
        if here:
            # between two halts, at one it runs through
            print(f" >>   -  {here['name']} {timing.rs_text(here['arr'], now)}")
        late = stop["arr_late"] if stop["arr_late"] is not None else stop["dep_late"]
        mark = ">>" if stop["here"] else "  "
        print(
            f" {mark} {stop['index']:>3}  {stop['name'][:22]:<22} PF {stop['pf']:<3} "
            f"arr {timing.sch_text(stop['sch_arr'], start):>13} / "
            f"{timing.rs_text(stop['arr'], now):<14} "
            f"dep {timing.sch_text(stop['sch_dep'], start):>13} / "
            f"{timing.rs_text(stop['dep'], now):<14} {timing.late_text(late)}"
        )


async def info_command(engine: Engine, train_no: str):
    print(f"{train_no}: fetching where it is…")
    details = await engine.train_details(train_no)
    if details:
        show_details(details)


def run_command(engine: Engine, cmd: str, arg: str):
    global info_task
    if cmd == "help":
        print(HELP)
    elif cmd == "trains":
        show_trains(engine)
    elif cmd == "queue":
        show_queue(engine)
    elif cmd == "skip":
        engine.skip()
    elif cmd == "pause":
        engine.pause()
        print("Paused.")
    elif cmd == "resume":
        engine.resume()
        print("Resumed.")
    elif cmd == "fetch":
        engine.fetch_now()
    elif cmd == "clear":
        engine.clear_queue()
        print("Queue cleared.")
    elif cmd == "vol":
        if arg:
            if not arg.isdigit():
                print("Volume is a number from 0 to 100.")
                return
            engine.set_volume(int(arg))
        print(f"Volume: {player.volume}%")
    elif cmd == "mute":
        engine.set_muted(not player.muted)
        print("Muted." if player.muted else f"Unmuted, volume: {player.volume}%")
    elif cmd == "announce":
        if not engine.announce(arg):
            print(f"No announcement for train {arg}, see trains.")
    elif cmd == "info":
        if not any(row["no"] == arg for row in engine.board):
            print("Usage: info <train on the board>")
            return
        # in the background, a captcha it raises needs the prompt
        info_task = asyncio.create_task(info_command(engine, arg))
    elif cmd == "pf":
        train_no, _, pf = arg.partition(" ")
        if not any(row["no"] == train_no for row in engine.board):
            print("Usage: pf <train on the board> [platform]")
            return
        engine.set_pf(train_no, pf)
    elif cmd in ("arr", "dep"):
        train_no, _, time_ = arg.partition(" ")
        if not any(row["no"] == train_no for row in engine.board):
            print(f"Usage: {cmd} <train on the board> [HH:MM]")
            return
        engine.set_time(train_no, cmd, time_)
    elif cmd == "ignore":
        ignore_command(engine, arg)
    elif cmd == "settings":
        show_settings()
    elif cmd == "set":
        set_command(engine, arg)
    elif cmd == "defaults":
        engine.apply_settings(settings.DEFAULTS | {"volume": player.volume})
        print("Settings back to the defaults.")
    elif cmd == "log":
        n = int(arg) if arg.isdigit() else 20
        print("\n".join(list(engine.logs)[-n:]))
    elif cmd == "station":
        found = find_station(arg) if arg else None
        if not found:
            print("Usage: station <name or code>")
            return
        engine.set_station(*found)
    elif cmd == "stop":
        engine.stop()
    elif cmd == "start":
        if not engine.stopped:
            print("Already announcing, stop first.")
            return
        engine.set_station(engine.stn_code, engine.stn_name)
    else:
        print(f"Unknown command: {cmd}, try help")


async def command_loop(engine: Engine, lines: asyncio.Queue):
    while True:
        line = await lines.get()
        if line is None:
            return  # Ctrl+D
        line = line.strip()
        # a waiting captcha takes the line, the command prompt waits its turn
        if captcha_answer and not captcha_answer.done():
            captcha_answer.set_result(line)
            continue
        if not line:
            continue
        cmd, _, arg = line.partition(" ")
        cmd = cmd.lower()
        if cmd in ("quit", "exit"):
            return
        run_command(engine, cmd, arg.strip())


async def main():
    global stations, station_name_code
    build.load()

    stations = json.loads(STATIONS_FILE.read_text())
    station_name_code = {sta["name"]: code for code, sta in stations.items()} | {
        code: code for code in stations
    }
    picked = autocomplete("Select station:> ", set(station_name_code))
    # if it's a code, use it, if it's a name, look its code up
    stn_code = station_name_code.get(picked, picked)
    if stn_code not in stations:
        print("\nStation not found")
        return
    stn_name = stations[stn_code]["name"]

    engine = Engine(stn_code, stn_name, console_captcha_resolver)
    engine.listeners.append(on_event)
    # the blank line keeps this on screen once the last row goes to the status line
    print(f"\nStation selected: {stn_name}. Type help for commands.\n")

    loop = asyncio.get_running_loop()
    lines = asyncio.Queue()
    sys.stdout = sys.stderr = out
    with terminal_keys():
        setup_status()
        if hasattr(signal, "SIGWINCH"):  # not on windows
            loop.add_signal_handler(signal.SIGWINCH, setup_status)
        # daemon, so a key read that's waiting doesn't hold up quitting
        threading.Thread(target=read_lines, args=(loop, lines), daemon=True).start()

        status = asyncio.create_task(status_loop(engine))
        run = asyncio.create_task(engine.run())
        try:
            await command_loop(engine, lines)
        finally:
            run.cancel()
            status.cancel()
            player.stop()
            out.raw("\r\x1b[2K")  # no prompt left behind
            reset_status()
            sys.stdout, sys.stderr = sys.__stdout__, sys.__stderr__


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Exiting...")
        sys.exit(0)
