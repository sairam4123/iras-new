import asyncio
import math
import time

import pydub
from pydub.playback import _play_with_simpleaudio

volume = 100  # percent, 100 is the file as it is
muted = False  # silent, the volume is kept for unmuting

# filled while something plays
current: pydub.AudioSegment | None = None
play_obj = None
started_at = 0.0  # time.monotonic() when play_obj started
offset_ms = 0  # where in current play_obj started from
paused = False
stopped = False


def gain_db() -> float:
    if muted or volume <= 0:
        return -120  # silent
    return 20 * math.log10(volume / 100)


def position() -> int:
    if play_obj is None:
        return offset_ms
    return offset_ms + int((time.monotonic() - started_at) * 1000)


def start(from_ms: int):
    # simpleaudio can't change a sound once it plays, so volume changes and
    # resume start a new one from where the old one was
    global play_obj, started_at, offset_ms
    offset_ms = from_ms
    started_at = time.monotonic()
    if from_ms >= len(current):
        play_obj = None  # nothing left to play
        return
    play_obj = _play_with_simpleaudio(current[from_ms:] + gain_db())


async def play(seg: pydub.AudioSegment) -> bool:
    # returns False when stop() cut it short
    global current, paused, stopped
    current = seg
    paused = False
    stopped = False
    start(0)
    while not stopped:
        await asyncio.sleep(0.1)
        if paused:
            continue
        if play_obj is None or not play_obj.is_playing():
            break
    current = None
    return not stopped


def pause():
    global play_obj, offset_ms, paused
    if current is None or paused:
        return
    offset_ms = position()
    if play_obj:
        play_obj.stop()
    play_obj = None
    paused = True


def resume():
    global paused
    if current is None or not paused:
        return
    paused = False
    start(offset_ms)


def stop():
    global stopped
    if current is None:
        return
    stopped = True
    if play_obj:
        play_obj.stop()


def restart():
    # what's playing starts again from where it was, with the new gain
    if current is None or paused:
        return  # paused audio picks the gain up on resume
    from_ms = position()
    if play_obj:
        play_obj.stop()
    start(from_ms)


def set_volume(percent: int):
    global volume
    volume = max(0, min(percent, 100))
    restart()


def set_muted(on: bool):
    global muted
    muted = on
    restart()
