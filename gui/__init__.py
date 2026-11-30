import sys

from PySide6.QtWidgets import QApplication

from .map_picker import MapPicker
from .stations import load_map_layers, load_stations, nsg_label, search_stations

__all__ = [
    "MapPicker",
    "load_map_layers",
    "load_stations",
    "nsg_label",
    "search_stations",
    "run",
]


def run():
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("IRAS")

    stations = load_stations()
    picker = MapPicker(stations, load_map_layers(stations), on_pick=None)

    def on_pick(stn_code: str, stn_name: str):
        # the dashboard takes over from here once it exists
        print(f"Station selected: {stn_name} ({stn_code})")
        picker.close()

    picker.on_pick = on_pick
    picker.setWindowTitle("IRAS · Select station")
    picker.resize(1200, 800)
    picker.show()
    app.exec()
