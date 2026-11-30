import asyncio
import datetime
import json
import sys

import climage
from aioconsole import ainput, aprint
from fuzzywuzzy import process

from autocomplete import autocomplete
from iras import ROOT, build, player
from iras.build import TYPE_NAMES
from iras.engine import Engine

STATIONS_FILE = ROOT / "stations.json"

HELP = """Commands:
  trains              trains being announced
  queue               what plays next
  skip                stop the current announcement
  pause / resume      hold and continue playback
  fetch               fetch trains now
  clear               empty the queue
  vol [0-100]         show or set the volume
  announce <train>    play a train's announcement next
  log [n]             last n log lines (20)
  station <name>      switch station, name or code
  help                this
  quit                exit"""

stations: dict[str, dict] = {}
station_name_code: dict[str, str] = {}

# the captcha waiting for the next line typed, if any
captcha_answer: asyncio.Future | None = None


async def console_captcha_resolver(
    sd: str, keys: list[str], error: str, file: str
) -> str:
    global captcha_answer
    image = climage.convert(
        file, width=80, is_unicode=True, is_truecolor=True, is_256color=False
    )
    await aprint(image)
    await aprint(f"{error}\nPossible keys are: {keys}\nType the key and press Enter.")
    captcha_answer = asyncio.get_running_loop().create_future()
    try:
        key = await captcha_answer
    finally:
        captcha_answer = None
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


def find_station(text: str) -> tuple[str, str] | None:
    # name or code, close enough is fine, like the autocomplete at startup
    match = process.extractOne(text.upper(), station_name_code.keys())
    if not match:
        return None
    stn_code = station_name_code[match[0]]
    return stn_code, stations[stn_code]["name"]


def show_trains(engine: Engine):
    if not engine.trains:
        print("No trains being announced.")
        return
    for train in sorted(engine.trains.values(), key=lambda t: t["time"]):
        print(
            f"{train['no']:>6}  {train['name']:<32} PF {train['pf']:<3}"
            f" {train['time']:%H:%M}  {TYPE_NAMES[train['stage']]}"
        )


def show_queue(engine: Engine):
    if not engine.queue:
        print("Queue is empty.")
        return
    now = datetime.datetime.now()
    for entry in engine.queue_list():
        wait = max(0, int((entry["next_play"] - now).total_seconds()))
        repeat = f", again every {entry['repeat']} s" if entry["repeat"] else ""
        print(
            f"{entry['train_no']:>6}  {entry['name']:<32} {entry['stage']:<22}"
            f" {entry['plays_left']} left, next in {wait} s{repeat}"
        )


def run_command(engine: Engine, cmd: str, arg: str):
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
    elif cmd == "announce":
        if not engine.announce(arg):
            print(f"No announcement for train {arg}, see trains.")
    elif cmd == "log":
        n = int(arg) if arg.isdigit() else 20
        print("\n".join(list(engine.logs)[-n:]))
    elif cmd == "station":
        found = find_station(arg) if arg else None
        if not found:
            print("Usage: station <name or code>")
            return
        engine.set_station(*found)
    else:
        print(f"Unknown command: {cmd}, try help")


async def command_loop(engine: Engine):
    while True:
        try:
            line = await ainput("captcha> " if captcha_answer else "> ")
        except EOFError:
            return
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
        await aprint("Station not found")
        return
    stn_name = stations[stn_code]["name"]

    engine = Engine(stn_code, stn_name, console_captcha_resolver)
    engine.listeners.append(on_event)
    await aprint(f"\nStation selected: {stn_name}. Type help for commands.")

    run = asyncio.create_task(engine.run())
    await command_loop(engine)
    run.cancel()
    player.stop()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Exiting...")
        sys.exit(0)
