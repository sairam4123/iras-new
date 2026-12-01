import asyncio
import sys
import traceback

import qasync
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from iras import FROZEN, ROOT, build, player
from iras.engine import Engine

from .captcha import ask_captcha
from .dashboard import Dashboard
from .map_picker import MapPicker
from .stations import load_map_layers, load_stations
from .window import Window

# the train from assets/logo.png, on a rounded tile with the margin macOS icons have
ICON_FILE = ROOT / "assets" / "icon.png"


async def main():
    app = QApplication.instance()
    app.setApplicationName("IRAS")
    if not (FROZEN and sys.platform == "darwin"):
        # a built Mac app has the bundle's icon in the Dock, setting one here
        # would swap it for this file once the app is open
        app.setWindowIcon(QIcon(str(ICON_FILE)))
    # main ends on its own once the last window closes, Qt quitting the loop
    # first would cut it short
    app.setQuitOnLastWindowClosed(False)
    closed = asyncio.Event()
    app.lastWindowClosed.connect(closed.set)

    # voices load while the station is being picked
    loading = asyncio.create_task(asyncio.to_thread(build.load))

    stations = load_stations()
    picker = MapPicker(stations, load_map_layers(stations), on_pick=None)
    picked = asyncio.get_running_loop().create_future()

    def on_pick(stn_code: str, stn_name: str):
        if not picked.done():
            picked.set_result((stn_code, stn_name))

    picker.on_pick = on_pick
    window = Window(picker)
    window.resize(1200, 800)
    window.show()

    closing = asyncio.create_task(closed.wait())
    await asyncio.wait([picked, closing], return_when=asyncio.FIRST_COMPLETED)
    if not picked.done():
        return  # closed without picking

    stn_code, stn_name = picked.result()

    async def captcha_resolver(sd: str, keys: list[str], error: str, file: str) -> str:
        # a sheet on the window, over the map or the dashboard, whichever is up
        return await ask_captcha(window, keys, error, file)

    engine = Engine(stn_code, stn_name, captcha_resolver)
    window.add_dashboard(Dashboard(engine, stations, window.show_map))

    if not loading.done():
        engine.log("Loading voices")
    try:
        await loading
    except Exception as e:
        # the board still works, the window says why nothing is spoken
        engine.log(f"Loading voices failed, is FFmpeg installed? {e}")
        traceback.print_exc()
    run = asyncio.create_task(engine.run())
    try:
        await closing
    finally:
        run.cancel()
        player.stop()


def run():
    qasync.run(main())
