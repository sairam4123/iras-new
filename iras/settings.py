import copy
import json
import re

from . import DATA, build, player, vox
from .stages import COACH_POS_STAGES, STAGES

# what the settings page and the console change is saved here, only what's
# different from the defaults, which stay where each value lives
SETTINGS_FILE = DATA / "settings.json"

FETCH_EVERY = 70  # seconds between fetches, 1 minute 10 seconds

# words in a train's name that keep it off the board, True = ignored
IGNORED_TRAINS = {
    "PCET": True,
    "EMU": True,  # FAST EMU too
    "MEMU": True,
    "LOCAL": True,
    "JPP": True,  # parcel services
    "DEMU": False,
}

# settings that change how the announcements sound, the audio is rebuilt for these
AUDIO_KEYS = ["languages", "lang_gap", "speed", "intros"]


def current() -> dict:
    # a copy, so whoever edits it doesn't change anything until apply()
    return copy.deepcopy(
        {
            "ignored_trains": IGNORED_TRAINS,
            "fetch_every": FETCH_EVERY,
            "stages": STAGES,
            "coach_pos_stages": sorted(COACH_POS_STAGES),
            "languages": build.LANGUAGES,
            "lang_gap": build.LANG_GAP,
            "speed": vox.SPEED,
            "intros": {kind: list(intro) for kind, intro in build.INTROS.items()},
            "volume": player.volume,
        }
    )


DEFAULTS = current()  # before load() changes anything


def apply(values: dict):
    # dicts and lists are changed in place, so everything holding them sees it,
    # anything missing from values stays as it is
    global FETCH_EVERY
    if "ignored_trains" in values:
        IGNORED_TRAINS.clear()
        IGNORED_TRAINS.update(values["ignored_trains"])
    if "fetch_every" in values:
        FETCH_EVERY = int(values["fetch_every"])
    for name, stage in values.get("stages", {}).items():
        if name in STAGES:
            STAGES[name].update(stage)
    if "coach_pos_stages" in values:
        COACH_POS_STAGES.clear()
        COACH_POS_STAGES.update(values["coach_pos_stages"])
    if "languages" in values:
        build.LANGUAGES[:] = [lang for lang in values["languages"] if lang in vox.LANGS]
    if "lang_gap" in values:
        build.LANG_GAP = int(values["lang_gap"])
    if "speed" in values:
        vox.SPEED = float(values["speed"])
    for kind, intro in values.get("intros", {}).items():
        if kind in build.INTROS:
            build.INTROS[kind] = tuple(intro)
    if "volume" in values:
        player.set_volume(int(values["volume"]))


def changed(old: dict, new: dict) -> list[str]:
    return [key for key in new if old.get(key) != new[key]]


def load():
    if not SETTINGS_FILE.exists():
        return
    try:
        with open(SETTINGS_FILE, "r") as f:
            saved = json.load(f)
    except Exception as e:
        print(f"Can't read {SETTINGS_FILE.name}, using the defaults: {e}")
        return
    sound_files = build.intro_sound_files()
    for kind, intro in list(saved.get("intros", {}).items()):
        if intro[0] not in sound_files:
            print(f"Chime {intro[0]} is gone, {kind} keeps the default")
            del saved["intros"][kind]
    try:
        apply(saved)
    except Exception as e:
        print(f"Can't use {SETTINGS_FILE.name}, some values kept the defaults: {e}")


def save():
    values = current()
    saved = {key: values[key] for key in changed(DEFAULTS, values)}
    if "stages" in saved:
        # only the stages edited, a new default for the others still gets through
        saved["stages"] = {
            name: stage
            for name, stage in saved["stages"].items()
            if DEFAULTS["stages"].get(name) != stage
        }
    with open(SETTINGS_FILE, "w") as f:
        json.dump(saved, f, indent=2)


def ignored(train_name: str) -> bool:
    # whole words, so EMU doesn't catch DEMU or MEMU
    name = train_name.upper()
    return any(
        on and re.search(rf"\b{re.escape(word)}\b", name)
        for word, on in IGNORED_TRAINS.items()
    )
