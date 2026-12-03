import asyncio
import json
import traceback
from pathlib import Path
from typing import Any

import pydub

from . import DATA, ROOT, names, vox
from .templates import (
    arrival,
    arrival_late,
    arrival_middle,
    arrival_middle_late,
    arrival_middle_on_time,
    arrival_on,
    arrival_on_middle,
    arrival_on_time,
    arrival_shortly,
    arrival_shortly_middle,
    coach_pos,
    departure,
    departure_ready,
    departure_ready_late,
    no_info,
    on_platform,
)

TYPES = {
    "arrival_shortly": 1,
    "arrival_on": 2,
    "on_platform": 3,
    "arrival": 4,
    "departure_ready": 5,
    "departure": 6,
    "arrival_shortly_middle": 8,
    "arrival_on_middle": 9,
    "arrival_middle": 10,
    "no_info": 7,
    # what a stage's audio is made from instead when it says the delay, not stages
    "arrival_on_time": 11,
    "arrival_late": 12,
    "arrival_middle_on_time": 13,
    "arrival_middle_late": 14,
    "departure_ready_late": 15,
}
TYPE_NAMES = {ann_type: name for name, ann_type in TYPES.items()}

LANGUAGES = ["ta", "hi", "en"]  # spoken in this order
LANG_GAP = 500  # ms of silence after each language
ANNOUNCEMENTS_PATH = DATA / "anns" / "trains"
INTRO_SOUNDS_FOLDER = ROOT / "announcers" / "sounds"

# chime played before each kind of announcement, (file, times, gain in dB)
INTROS = {
    "train": ("Announcement_notification.wav", 2, 5),
    "coach_pos": ("Announcement_notification.wav", 2, 0),
}

# file name -> sound, filled by load() and by intro_for when settings pick another
intro_sounds: dict[str, pydub.AudioSegment] = {}

TEXT_GAP = " " * 8  # between languages on the ticker
STATION_KEYS = ("src", "dest", "via")  # said in lower case, shown capitalised

# announcement file name -> what it says, for the dashboard's ticker. a rebuild
# writes the same file, so the text is replaced with the audio
ANN_TEXTS_FILE = DATA / "anns" / "texts.json"
ann_texts: dict[str, str] = {}

ann_types_text = {
    TYPES["arrival"]: arrival,
    TYPES["arrival_shortly"]: arrival_shortly,
    TYPES["arrival_on"]: arrival_on,
    TYPES["departure"]: departure,
    TYPES["departure_ready"]: departure_ready,
    TYPES["on_platform"]: on_platform,
    TYPES["no_info"]: no_info,
    TYPES["arrival_middle"]: arrival_middle,
    TYPES["arrival_on_middle"]: arrival_on_middle,
    TYPES["arrival_shortly_middle"]: arrival_shortly_middle,
    TYPES["arrival_on_time"]: arrival_on_time,
    TYPES["arrival_late"]: arrival_late,
    TYPES["arrival_middle_on_time"]: arrival_middle_on_time,
    TYPES["arrival_middle_late"]: arrival_middle_late,
    TYPES["departure_ready_late"]: departure_ready_late,
}

def load():
    global intro_sounds
    names.load()
    vox.load()
    ANNOUNCEMENTS_PATH.mkdir(parents=True, exist_ok=True)
    intro_sounds = {
        file: vox.load_audio(INTRO_SOUNDS_FOLDER / file)
        for file, _, _ in INTROS.values()
    }
    if ANN_TEXTS_FILE.exists():
        try:
            ann_texts.update(json.loads(ANN_TEXTS_FILE.read_text(encoding="utf-8")))
        except Exception as e:
            print(f"Can't read {ANN_TEXTS_FILE}, the ticker starts empty: {e}")


def save_text(ann_file: Path, text: str):
    ann_texts[ann_file.name] = text
    ANN_TEXTS_FILE.write_text(
        json.dumps(ann_texts, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def intro_sound_files() -> list[str]:
    return sorted(
        fp.name for fp in INTRO_SOUNDS_FOLDER.iterdir() if fp.suffix in (".wav", ".mp3")
    )


def intro_for(kind: str) -> pydub.AudioSegment:
    file, times, gain = INTROS[kind]
    if file not in intro_sounds:
        intro_sounds[file] = vox.load_audio(INTRO_SOUNDS_FOLDER / file)
    return intro_sounds[file] * times + gain


def match_type(ann_type: int, lang: str) -> list[str]:
    return ann_types_text.get(ann_type, no_info).get(lang, [])


async def fetch_coach_pos(etrain, train_no: str, train_name: str) -> list[str]:
    # the caller's session, a new one would start from auth.cache and could be
    # asked for a captcha the caller's session has just solved
    positions = await etrain.get_coach_positions(train_no, train_name.replace(" ", "-"))
    if not positions:
        raise ValueError(f"no coach positions for {train_no}")

    # each coach and its position is a clip of its own, said as one line
    # tts reads "S3: 3" as "S3 is to 3"
    coach_pos_hints = []
    for coach_p, c_name in sorted(
        positions.items(), key=lambda pos: int(pos[0]) if pos[0].isdigit() else 999
    ):
        coach_pos_hints += [names.coach_pos_abbv.get(c_name, c_name), coach_p]
    print("Coach positions:", coach_pos_hints)
    return coach_pos_hints


async def build_coach_pos(train_no: str, train_name: str, coach_pos_hints: list[str]):
    # apart from fetching, so a settings change can rebuild it without etrain.info
    train = {
        "no": train_no,
        "name": names.spoken_train_name(train_name),
        "coach_pos": coach_pos_hints,
    }
    announcement = await vox.create_announcement_sound(coach_pos["en"], train, "en")
    ann_file = (
        ANNOUNCEMENTS_PATH / f"{train_no}_{train_name.replace(' ', '_')}_coach_pos.mp3"
    )
    announcement = (
        intro_for("coach_pos") + pydub.AudioSegment.silent(duration=500) + announcement
    )
    # ffmpeg takes a while, off the loop so the dashboard doesn't freeze
    await asyncio.to_thread(announcement.export, str(ann_file), format="mp3")
    save_text(
        ann_file, vox.announcement_text(coach_pos["en"], written(train, train_name), "en")
    )
    return ann_file


def written(train: dict[str, Any], train_name: str) -> dict[str, Any]:
    # the ticker's values: the name as on the board, station names capitalised
    shown = train | {"name": train_name}
    for key in STATION_KEYS:
        value = train.get(key)
        if isinstance(value, list):
            shown[key] = [name.title() for name in value]
        elif value:
            shown[key] = value.title()
    return shown


def announcement_text(ann_type, train: dict[str, Any], train_name: str) -> str:
    # in the order create_announcement_for says them
    shown = written(train, train_name)
    return TEXT_GAP.join(
        vox.announcement_text(hints, shown, lang)
        for lang in LANGUAGES
        if (hints := match_type(ann_type, lang))
    )


async def create_announcement_for(ann_type, train: dict[str, Any], languages=LANGUAGES):
    segments = []
    tasks = []
    for lang in languages:
        try:
            ann_text_hints = match_type(ann_type, lang)
            if not ann_text_hints:
                print(
                    f"No announcement text found for type {ann_type} in language {lang}. Skipping."
                )
                continue
            seg = asyncio.create_task(
                vox.create_announcement_sound(ann_text_hints, train, lang)
            )

            tasks.append(seg)

        except Exception as e:
            print(f"Error generating for language: {lang}", e)
            traceback.print_exc()
            break
        except KeyboardInterrupt:
            print("Interrupted while generating announcement.")
            break

    segments = await asyncio.gather(*tasks)
    final_segment = pydub.AudioSegment.silent(duration=0)
    for segment in segments:
        if not segment:
            print("Skipping empty segment.")
            continue
        final_segment += segment + pydub.AudioSegment.silent(duration=LANG_GAP)

    return intro_for("train") + pydub.AudioSegment.silent(duration=500) + final_segment


async def build_announcement(train_no: str, train_name: str, ann_type, train: dict):
    # one file per train and type, so a newer build never replaces audio that is
    # still waiting in the queue under another type
    announcement = await create_announcement_for(ann_type, train, languages=LANGUAGES)
    type_name = TYPE_NAMES.get(ann_type, str(ann_type))
    ann_file = (
        ANNOUNCEMENTS_PATH / f"{train_no}_{train_name.replace(' ', '_')}_{type_name}.mp3"
    )
    await asyncio.to_thread((announcement + 3).export, str(ann_file), format="mp3")
    save_text(ann_file, announcement_text(ann_type, train, train_name))
    return ann_file
