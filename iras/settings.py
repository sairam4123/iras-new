import json
import re

from . import ROOT

# what the dashboard and the console change is saved here, anything missing
# keeps the default below
SETTINGS_FILE = ROOT / "settings.json"

# words in a train's name that keep it off the board, True = ignored
IGNORED_TRAINS = {
    "PCET": True,
    "EMU": True,  # FAST EMU too
    "MEMU": True,
    "LOCAL": True,
    "JPP": True,  # parcel services
    "DEMU": False,
}


def load():
    if not SETTINGS_FILE.exists():
        return
    try:
        with open(SETTINGS_FILE, "r") as f:
            saved = json.load(f)
    except Exception as e:
        print(f"Can't read {SETTINGS_FILE.name}, using the defaults: {e}")
        return
    if "ignored_trains" in saved:
        # changed in place, so everything holding the dict sees it
        IGNORED_TRAINS.clear()
        IGNORED_TRAINS.update(saved["ignored_trains"])


def save():
    with open(SETTINGS_FILE, "w") as f:
        json.dump({"ignored_trains": IGNORED_TRAINS}, f, indent=2)


def ignored(train_name: str) -> bool:
    # whole words, so EMU doesn't catch DEMU or MEMU
    name = train_name.upper()
    return any(
        on and re.search(rf"\b{re.escape(word)}\b", name)
        for word, on in IGNORED_TRAINS.items()
    )
