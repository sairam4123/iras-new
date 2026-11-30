import os
import shutil
import sys
from pathlib import Path

# the project folder, so files are found no matter where iras is started from.
# in a built app it's inside the bundle, read only
ROOT = Path(__file__).resolve().parent.parent
FROZEN = getattr(sys, "frozen", False)  # set by PyInstaller


def user_folder() -> Path:
    # where each system keeps an app's own files
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "IRAS"
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home())) / "IRAS"
    share = os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")
    return Path(share) / "IRAS"


# what iras writes: settings, the station list, the announcements and their
# phrase cache, etrain.info's session. the project folder when run from source,
# the user's folder in a built app, which an update would otherwise wipe
DATA = user_folder() if FROZEN else ROOT

# where FFmpeg is usually installed: Homebrew on Apple Silicon and on Intel,
# MacPorts. an app opened from Finder only gets /usr/bin:/bin:/usr/sbin:/sbin
FFMPEG_FOLDERS = ["/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin"]

if FROZEN:
    path = os.environ.get("PATH", "").split(os.pathsep)
    os.environ["PATH"] = os.pathsep.join(
        path + [folder for folder in FFMPEG_FOLDERS if folder not in path]
    )
    DATA.mkdir(parents=True, exist_ok=True)
    # the bundle's copies to start from, added to from then on
    if not (DATA / "stations.json").exists():
        shutil.copy(ROOT / "stations.json", DATA / "stations.json")
    if not (DATA / "anns" / "cache").exists() and (ROOT / "anns" / "cache").exists():
        shutil.copytree(ROOT / "anns" / "cache", DATA / "anns" / "cache")
    # etrainlib keeps its session in .etrain-cache wherever it's started, and an
    # app opened from Finder starts in /
    os.chdir(DATA)
