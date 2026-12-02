from PySide6.QtWidgets import QStackedWidget, QVBoxLayout, QWidget

from .about import add_menu_bar

MAP_TITLE = "IRAS · Select station"


class Window(QWidget):
    # the map and the dashboard take turns in this one window, Back and Return
    # swap what's in it instead of opening another
    def __init__(self, picker):
        super().__init__()
        self.picker = picker
        self.dashboard = None  # added once the first station is picked
        self.pages = QStackedWidget()
        self.pages.addWidget(picker)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setMenuBar(add_menu_bar(self))  # takes no room on macOS
        layout.addWidget(self.pages)
        self.setWindowTitle(MAP_TITLE)

    def add_dashboard(self, dashboard):
        self.dashboard = dashboard
        self.pages.addWidget(dashboard)
        self.picker.on_pick = self.pick_station
        self.picker.on_resume = self.show_dashboard
        self.picker.on_stop = dashboard.engine.stop
        self.show_dashboard()

    def show_map(self):
        # the announcements carry on until another station is picked or stopped
        engine = self.dashboard.engine
        self.picker.set_running([] if engine.stopped else [engine.stn_code])
        self.pages.setCurrentWidget(self.picker)
        self.setWindowTitle(MAP_TITLE)

    def show_dashboard(self):
        self.pages.setCurrentWidget(self.dashboard)
        # the dashboard keeps its station's title, it shows here while it's up
        self.setWindowTitle(self.dashboard.windowTitle())

    def pick_station(self, stn_code: str, stn_name: str):
        self.dashboard.pick_station(stn_code, stn_name)
        self.show_dashboard()
