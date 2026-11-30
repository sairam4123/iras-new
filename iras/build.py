import asyncio
import io
import traceback
from typing import Any

import pydub

from etrainlib import async_default_captcha_resolver
from etrainlib._async import ETrainAPIAsync

from . import ROOT, names, vox
from .speaker import t2s
from .templates import (
    arrival,
    arrival_middle,
    arrival_on,
    arrival_on_middle,
    arrival_shortly,
    arrival_shortly_middle,
    departure,
    departure_ready,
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
}
TYPE_NAMES = {ann_type: name for name, ann_type in TYPES.items()}

LANGUAGES = ["ta", "hi", "en"]
ANNOUNCEMENTS_PATH = ROOT / "anns" / "trains"
INTRO_SOUNDS_FOLDER = ROOT / "announcers" / "sounds"

# chime played before each kind of announcement, (file, times, gain in dB)
INTROS = {
    "train": ("Announcement_notification.wav", 2, 5),
    "coach_pos": ("Announcement_notification.wav", 2, 0),
}

# filled by load(), file name -> sound
intro_sounds: dict[str, pydub.AudioSegment] = {}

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
}

coach_pos_ann = """
Your kind attention please! Train number: {train[no]} {train[name]}. Coach position from engine:
{train[coach_pos]}.
"""


def load():
    global intro_sounds
    names.load()
    vox.load()
    ANNOUNCEMENTS_PATH.mkdir(parents=True, exist_ok=True)
    intro_sounds = {
        file: vox.load_audio(INTRO_SOUNDS_FOLDER / file)
        for file, _, _ in INTROS.values()
    }


def intro_for(kind: str) -> pydub.AudioSegment:
    file, times, gain = INTROS[kind]
    return intro_sounds[file] * times + gain


def match_type(ann_type: int, lang: str) -> list[str]:
    return ann_types_text.get(ann_type, no_info).get(lang, [])


async def coach_pos_main(
    train_no: str, train_name: str, captcha_resolver=async_default_captcha_resolver
):
    train_correct_number = " ; ".join(train_no[:]) + " ;"

    async with ETrainAPIAsync(captcha_resolver=captcha_resolver) as etrain:
        coach_pos = await etrain.get_coach_positions(
            train_no, train_name.replace(" ", "-")
        )

    coach_pos_str = ";".join(
        f"{names.coach_pos_abbv.get(c_name, c_name)}: {coach_p}"
        for coach_p, c_name in coach_pos.items()
    )

    print(coach_pos_str)
    msg = coach_pos_ann.format_map(
        {
            "train": {
                "no": train_correct_number,
                "name": names.spoken_train_name(train_name),
                "coach_pos": coach_pos_str,
            }
        }
    )
    print(msg)
    with io.BytesIO() as f:
        t2s(msg, f, lang="en-IN")
        f.seek(0)
        silent = pydub.AudioSegment.silent(duration=500)
        announcement = pydub.AudioSegment.from_file(f)

        ann_file = (
            ANNOUNCEMENTS_PATH
            / f"{train_no}_{train_name.replace(' ', '_')}_coach_pos.wav"
        )
        (intro_for("coach_pos") + silent + announcement).export(
            str(ann_file), format="wav"
        )

    return ann_file


async def create_announcement_for(
    ann_type, train: dict[str, Any], languages=LANGUAGES, delta=500
):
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
        final_segment += segment + pydub.AudioSegment.silent(duration=delta)

    return intro_for("train") + pydub.AudioSegment.silent(duration=500) + final_segment


async def build_announcement(train_no: str, train_name: str, ann_type, train: dict):
    # one file per train and type, so a newer build never replaces audio that is
    # still waiting in the queue under another type
    announcement = await create_announcement_for(ann_type, train, languages=LANGUAGES)
    type_name = TYPE_NAMES.get(ann_type, str(ann_type))
    ann_file = (
        ANNOUNCEMENTS_PATH / f"{train_no}_{train_name.replace(' ', '_')}_{type_name}.mp3"
    )
    (announcement + 3).export(str(ann_file), format="mp3")
    return ann_file
