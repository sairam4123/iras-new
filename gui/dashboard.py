import datetime

from PySide6.QtCore import QItemSelectionModel, QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSlider,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from iras import player, timing
from iras.engine import Engine
from iras.stages import STAGE_LABELS

from .about import brand_mark
from .icons import icon, set_icon
from .settings import SettingsPage
from .spinner import Spinner, spinner_cell
from .stations import station_name

REFRESH_MS = 500  # progress bar and countdowns
LOG_HEIGHT = 180  # px, the log panel when it's open
LOG_LINES = 200  # same as engine.logs
QUEUE_WIDTH = 340  # px, the queue sidebar when it opens
ICON_SIZE = QSize(16, 16)

BOARD_COLUMNS = [
    "No.",
    "Name",
    "From",
    "To",
    "PF",
    "Sch. arr",
    "Exp. arr",
    "Sch. dep",
    "Exp. dep",
    "Delay",
    "Stage",
    "",  # play / pause button
]
BOARD_NAME_COLUMN = 1
PF_COLUMN = 4  # double click to set the platform
PLAY_COLUMN = 11
QUEUE_COLUMNS = ["Train", "Stage", "Left", "Next"]
QUEUE_STAGE_COLUMN = 1
QUEUE_NEXT_COLUMN = 3  # countdown, redrawn every refresh
# long names and log lines get cut instead of widening the window
FIT_WIDTH = QSizePolicy.Policy.Ignored


def mmss(seconds: float) -> str:
    seconds = int(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}"


def stage_label(stage: str | None) -> str:
    if not stage:
        return ""
    return STAGE_LABELS.get(stage, stage.upper())


def make_table(columns: list[str], stretch: int) -> QTableWidget:
    table = QTableWidget(0, len(columns), objectName="table")
    table.setHorizontalHeaderLabels(columns)
    table.verticalHeader().hide()
    table.setShowGrid(False)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    header = table.horizontalHeader()
    header.setHighlightSections(False)
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft)
    header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
    return table


def table_item(text: str, tip: str = "", editable=False) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    if tip:
        item.setToolTip(tip)
    if not editable:
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
    return item


def card_with_header(title: str, *buttons) -> tuple[QFrame, QVBoxLayout]:
    card = QFrame(objectName="card")
    header = QHBoxLayout()
    header.addWidget(QLabel(title, objectName="heading"))
    header.addStretch()
    for btn in buttons:
        header.addWidget(btn)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(14, 12, 14, 12)
    layout.setSpacing(8)
    layout.addLayout(header)
    return card, layout


def icon_button(name: str, tip: str, text: str) -> QPushButton:
    # icon only where there is one, the text where there isn't
    btn = QPushButton(objectName="secondary", toolTip=tip)
    btn.setIconSize(ICON_SIZE)
    set_icon(btn, name, text)
    return btn


class Dashboard(QWidget):
    def __init__(self, engine: Engine, stations: dict[str, dict], on_back):
        super().__init__(objectName="dashboard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)  # for the background
        self.engine = engine
        self.stations = stations
        self.on_back = on_back  # shows the station map in the dashboard's place
        self.board_rows: list[dict] = []  # board row in each trains table row
        self.queue_rows: list[dict] = []  # queue entry in each queue table row
        self.play_buttons: dict[str, QToolButton] = {}  # train no -> its button
        self.filling = False  # the board is being redrawn, not edited
        self.selected_no: str | None = None  # train selected on the board and queue
        self.selecting = False  # tables redrawn or selected in code, not clicked
        self.paused_shown: bool | None = None  # what the pause button shows

        # station, fetching, queue and settings
        self.station = QLabel(objectName="title")
        back_btn = QPushButton("Back", objectName="secondary")
        back_btn.setToolTip("Back to the station map")
        back_btn.setIcon(icon("back"))
        back_btn.setIconSize(ICON_SIZE)
        back_btn.clicked.connect(lambda: self.on_back())
        self.fetch_status = QLabel(objectName="detail")
        # wide enough for every countdown, so the buttons don't shift each second
        self.fetch_status.setMinimumWidth(120)
        self.fetch_status.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.fetch_btn = icon_button("fetch", "Fetch now", "Fetch now")
        self.fetch_btn.clicked.connect(engine.fetch_now)
        self.queue_btn = QPushButton(objectName="secondary", checkable=True)
        self.queue_btn.setIcon(icon("queue"))
        self.queue_btn.setIconSize(ICON_SIZE)
        self.queue_btn.setToolTip("Show or hide the queue")
        self.queue_btn.toggled.connect(self.show_queue_panel)
        settings_btn = icon_button("settings", "Settings", "Settings")
        settings_btn.clicked.connect(self.open_settings)
        top = QHBoxLayout()
        top.setSpacing(10)
        top.addWidget(brand_mark())
        top.addSpacing(8)
        top.addWidget(self.station)
        top.addWidget(back_btn)
        top.addStretch()
        top.addWidget(self.fetch_status)
        top.addWidget(self.fetch_btn)
        top.addWidget(self.queue_btn)
        top.addWidget(settings_btn)

        # now playing
        self.state = QLabel(objectName="state")
        self.playing = QLabel(objectName="playing")
        self.playing.setSizePolicy(FIT_WIDTH, QSizePolicy.Policy.Preferred)
        self.playing_detail = QLabel(objectName="detail")
        self.progress = QProgressBar(objectName="progress", textVisible=False)
        self.progress.setRange(0, 1000)
        self.elapsed = QLabel(objectName="detail")
        self.elapsed.setMinimumWidth(80)
        self.pause_btn = QPushButton(objectName="secondary")
        self.pause_btn.setIconSize(ICON_SIZE)
        self.pause_btn.clicked.connect(self.toggle_pause)
        skip_btn = icon_button("skip", "Skip this announcement", "Skip")
        skip_btn.clicked.connect(engine.skip)
        self.mute_btn = QPushButton(objectName="secondary")
        self.mute_btn.setIconSize(ICON_SIZE)
        self.mute_btn.clicked.connect(lambda: engine.set_muted(not player.muted))
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(player.volume)
        self.volume.setFixedWidth(120)
        self.volume_label = QLabel(objectName="detail")
        self.volume_label.setMinimumWidth(28)
        self.volume.valueChanged.connect(self.volume_moved)
        self.volume.sliderReleased.connect(self.apply_volume)
        self.show_volume(player.volume)

        now_card = QFrame(objectName="card")
        row1 = QHBoxLayout()
        row1.setSpacing(10)
        row1.addWidget(self.state)
        row1.addWidget(self.playing, 1)
        row1.addWidget(self.playing_detail)
        row2 = QHBoxLayout()
        row2.setSpacing(10)
        row2.addWidget(self.progress, 1)
        row2.addWidget(self.elapsed)
        row2.addWidget(self.pause_btn)
        row2.addWidget(skip_btn)
        row2.addSpacing(10)
        row2.addWidget(self.mute_btn)
        row2.addWidget(self.volume)
        row2.addWidget(self.volume_label)
        layout = QVBoxLayout(now_card)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(10)
        layout.addLayout(row1)
        layout.addLayout(row2)

        # the whole board, the queue in a sidebar next to it
        board_card, layout = card_with_header("Trains")
        self.board_table = make_table(BOARD_COLUMNS, BOARD_NAME_COLUMN)
        self.board_table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked)
        self.board_table.horizontalHeader().setSectionResizeMode(
            PLAY_COLUMN, QHeaderView.ResizeMode.Fixed
        )
        self.board_table.setColumnWidth(PLAY_COLUMN, 36)
        self.board_table.itemChanged.connect(self.pf_edited)
        self.board_table.itemSelectionChanged.connect(self.board_selected)
        # a fetch mid-edit would wipe what's being typed, so it waits for this
        self.board_table.itemDelegate().closeEditor.connect(
            lambda *_: QTimer.singleShot(0, lambda: self.show_board(self.engine.board))
        )
        # until there are trains, a spinner while fetching or why there are none
        self.empty_spinner = Spinner(22)
        self.empty_text = QLabel(objectName="detail")
        empty = QWidget()
        empty_layout = QVBoxLayout(empty)
        empty_layout.setSpacing(10)
        empty_layout.addStretch()
        empty_layout.addWidget(self.empty_spinner, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addWidget(self.empty_text, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addStretch()
        self.board_pages = QStackedWidget()
        self.board_pages.addWidget(self.board_table)
        self.board_pages.addWidget(empty)
        layout.addWidget(self.board_pages)

        clear_btn = icon_button("clear", "Clear the queue", "Clear")
        clear_btn.clicked.connect(engine.clear_queue)
        self.queue_card, layout = card_with_header("Queue", clear_btn)
        self.queue_table = make_table(QUEUE_COLUMNS, QUEUE_STAGE_COLUMN)
        self.queue_table.itemSelectionChanged.connect(self.queue_selected)
        layout.addWidget(self.queue_table)

        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(12)
        self.split.addWidget(board_card)
        self.split.addWidget(self.queue_card)
        self.split.setStretchFactor(0, 1)  # the board takes what the window gains

        # log, collapsed it shows only the last line
        self.log_btn = QToolButton(objectName="toggle", text="Log")
        self.log_btn.setIconSize(QSize(12, 12))
        self.log_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.log_btn.clicked.connect(self.toggle_log)
        self.last_log = QLabel(objectName="detail")
        self.last_log.setSizePolicy(FIT_WIDTH, QSizePolicy.Policy.Preferred)
        self.log_view = QPlainTextEdit(objectName="log", readOnly=True)
        self.log_view.setMaximumBlockCount(LOG_LINES)
        self.log_view.setFixedHeight(LOG_HEIGHT)
        for line in engine.logs:
            self.log_view.appendPlainText(line)
        self.last_log.setText(engine.logs[-1] if engine.logs else "")

        log_card = QFrame(objectName="card")
        header = QHBoxLayout()
        header.setSpacing(12)
        header.addWidget(self.log_btn)
        header.addWidget(self.last_log, 1)
        header.addStretch()  # keeps the button left while the last line is hidden
        layout = QVBoxLayout(log_card)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(8)
        layout.addLayout(header)
        layout.addWidget(self.log_view)
        self.show_log(False)

        self.main_page = QWidget()
        layout = QVBoxLayout(self.main_page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        layout.addLayout(top)
        layout.addWidget(now_card)
        layout.addWidget(self.split, 1)
        layout.addWidget(log_card)

        # the settings take the whole window, Back brings the dashboard back
        self.settings_page = SettingsPage(engine, self.close_settings)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.main_page)
        self.pages.addWidget(self.settings_page)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.pages)

        self.timer = QTimer(self)
        self.timer.setInterval(REFRESH_MS)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()

        engine.listeners.append(self.on_event)
        self.show_station()
        self.show_board(engine.board)
        self.show_queue(engine.queue_list())
        self.queue_btn.setChecked(True)
        self.refresh()

    # ---- engine events, they come in on the same loop as the window ----

    def on_event(self, kind: str, data):
        if kind == "log":
            self.log_view.appendPlainText(data)
            self.last_log.setText(data)
        elif kind == "board":
            self.show_board(data)
        elif kind == "queue":
            self.show_queue(data)
        elif kind in ("now_playing", "fetching"):
            self.refresh()
        elif kind == "muted":
            self.show_volume(self.volume.value())

    def show_station(self):
        stn = self.stations.get(self.engine.stn_code)
        name = station_name(stn) if stn else self.engine.stn_name.title()
        self.station.setText(f"{name} ({self.engine.stn_code})")
        self.setWindowTitle(f"IRAS · {name}")

    def station_tip(self, stn_code: str) -> str:
        stn = self.stations.get(stn_code)
        return station_name(stn) if stn else stn_code

    def show_board(self, rows: list[dict]):
        table = self.board_table
        if table.state() == QAbstractItemView.State.EditingState:
            return  # a platform is being typed, closeEditor redraws after
        now = datetime.datetime.now()
        self.filling = True
        self.selecting = True  # select_train puts the selection back after
        self.board_rows = rows
        self.play_buttons = {}
        table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            pf = table_item(row["pf"], "Double click to set the platform", True)
            if row["pf_set"]:
                font = pf.font()
                font.setBold(True)  # set by hand
                pf.setFont(font)
                pf.setToolTip("Set by hand, clear it to use etrain.info's")
            values = [
                table_item(row["no"]),
                table_item(row["name"]),
                table_item(row["src"], self.station_tip(row["src"])),
                table_item(row["dest"], self.station_tip(row["dest"])),
                pf,
                table_item(row["sch_arr"] if row["sch_arr"] != "--" else "–"),
                table_item(timing.clock_text(row["exp_arr"], now)),
                table_item(row["sch_dep"] if row["sch_dep"] != "--" else "–"),
                table_item(timing.clock_text(row["exp_dep"], now)),
                table_item(timing.board_delay(row)),
                table_item(stage_label(row["stage"])),
                table_item(""),
            ]
            for col, item in enumerate(values):
                table.setItem(i, col, item)
            if row["building"]:
                tip = "Making the announcement"
                table.setCellWidget(i, PLAY_COLUMN, spinner_cell(tip))
            elif row["stage"]:
                btn = self.play_button(row["no"])
                self.play_buttons[row["no"]] = btn
                table.setCellWidget(i, PLAY_COLUMN, btn)
            else:
                table.removeCellWidget(i, PLAY_COLUMN)  # nothing to announce
        self.filling = False
        self.refresh_play_buttons()
        self.select_train(self.selected_no)  # redrawn on every fetch, same train
        self.refresh_empty_board()

    def play_button(self, train_no: str) -> QToolButton:
        btn = QToolButton(objectName="play")
        btn.setIconSize(ICON_SIZE)
        btn.setProperty("shown", None)  # set by refresh_play_buttons
        btn.clicked.connect(lambda: self.play_clicked(train_no))
        return btn

    def show_queue(self, entries: list[dict]):
        self.selecting = True  # select_train puts the selection back after
        self.queue_rows = entries
        self.queue_table.setRowCount(len(entries))
        for i, entry in enumerate(entries):
            tip = entry["name"]
            if entry["repeat"]:
                tip += f", again every {mmss(entry['repeat'])}"
            values = [
                table_item(entry["train_no"], tip),
                table_item(stage_label(entry["stage"]), tip),
                table_item(str(entry["plays_left"])),
                table_item(""),  # filled by refresh_queue_times
            ]
            for col, item in enumerate(values):
                self.queue_table.setItem(i, col, item)
            if entry["building"]:
                tip = "Making the announcement"
                self.queue_table.setCellWidget(i, QUEUE_NEXT_COLUMN, spinner_cell(tip))
            else:
                self.queue_table.removeCellWidget(i, QUEUE_NEXT_COLUMN)
        self.select_train(self.selected_no)
        self.queue_btn.setText(f"Queue ({len(entries)})")
        self.refresh_queue_times()

    def show_queue_panel(self, visible: bool):
        self.queue_card.setVisible(visible)
        if visible:
            total = sum(self.split.sizes())
            self.split.setSizes([max(0, total - QUEUE_WIDTH), QUEUE_WIDTH])

    # ---- redrawn every REFRESH_MS ----

    def refresh(self):
        self.refresh_now_playing()
        self.refresh_queue_times()
        self.refresh_fetch()

    def refresh_now_playing(self):
        engine = self.engine
        entry = engine.now_playing
        if entry:
            state = "PAUSED" if player.paused else "PLAYING"
            total = entry["seconds"]
            done = min(player.position() / 1000, total)
            pf = engine.trains.get(entry["train_no"], {}).get("pf", "")
            details = [stage_label(entry["stage"]), f"PF {pf}" if pf else ""]
            self.playing.setText(f"{entry['train_no']}  {entry['name']}")
            self.playing_detail.setText("  ·  ".join(d for d in details if d))
            self.progress.setValue(int(1000 * done / total) if total else 1000)
            self.elapsed.setText(f"{mmss(done)} / {mmss(total)}")
        else:
            if engine.paused:
                state, text = "PAUSED", "Queue held"
            elif not engine.queue:
                state, text = "IDLE", "Queue empty"
            elif not any(e["ann_file"] for e in engine.queue.values()):
                state, text = "IDLE", "Making the announcements…"
            else:
                ready = [e for e in engine.queue.values() if e["ann_file"]]
                nxt = min(ready, key=lambda e: (e["next_play"], e["priority"]))
                wait = (nxt["next_play"] - datetime.datetime.now()).total_seconds()
                state = "IDLE"
                text = f"Next: {nxt['train_no']} {nxt['name']} in {mmss(max(0, wait))}"
            self.playing.setText(text)
            self.playing_detail.setText("")
            self.progress.setValue(0)
            self.elapsed.setText("")

        if self.state.text() != state:
            self.state.setText(state)
            # the colour comes from QLabel#state[state=...] in the stylesheet
            self.state.setProperty("state", state.lower())
            self.state.style().unpolish(self.state)
            self.state.style().polish(self.state)
        if self.paused_shown != engine.paused:
            self.paused_shown = engine.paused
            self.pause_btn.setText("")
            if engine.paused:
                set_icon(self.pause_btn, "play", "Resume")
                self.pause_btn.setToolTip("Resume")
            else:
                set_icon(self.pause_btn, "pause", "Pause")
                self.pause_btn.setToolTip("Pause")
        self.refresh_play_buttons()

    def refresh_play_buttons(self):
        # pause on the train that's playing, play everywhere else
        playing = self.engine.now_playing
        playing_no = playing["train_no"] if playing else None
        for train_no, btn in self.play_buttons.items():
            if train_no != playing_no:
                shown, name, text, tip = "play", "play", "Play", f"Play {train_no} now"
            elif self.engine.paused:
                shown, name, text, tip = "resume", "play", "Resume", "Resume"
            else:
                shown, name, text, tip = "pause", "pause", "Pause", "Pause"
            if btn.property("shown") == shown:
                continue  # only touch the ones that changed
            btn.setProperty("shown", shown)
            btn.setText("")
            set_icon(btn, name, text)
            btn.setToolTip(tip)

    def refresh_queue_times(self):
        now = datetime.datetime.now()
        playing = self.engine.now_playing
        playing_key = playing["key"] if playing else None
        for i, entry in enumerate(self.queue_rows):
            wait = (entry["next_play"] - now).total_seconds()
            if entry["building"]:
                text = ""  # the spinner from show_queue sits here
            elif entry["key"] == playing_key:
                text = "playing"
            elif entry["key"] in self.engine.cut_in or wait <= 0:
                text = "now"
            else:
                text = mmss(wait)
            self.queue_table.item(i, QUEUE_NEXT_COLUMN).setText(text)

    def refresh_fetch(self):
        engine = self.engine
        self.fetch_btn.setEnabled(not engine.fetching)
        if engine.fetching:
            self.fetch_status.setText("Fetching…")
        elif engine.next_fetch:
            wait = max(0, (engine.next_fetch - datetime.datetime.now()).total_seconds())
            self.fetch_status.setText(f"Next fetch in {mmss(wait)}")
        else:
            self.fetch_status.setText("Starting…")
        self.refresh_empty_board()

    def refresh_empty_board(self):
        engine = self.engine
        if self.board_rows:
            self.board_pages.setCurrentIndex(0)
            return
        self.board_pages.setCurrentIndex(1)
        waiting = engine.fetching or engine.next_fetch is None
        self.empty_spinner.setVisible(waiting)
        if waiting:
            text = "Fetching trains…"
        elif engine.fetch_failed:
            text = "Couldn't fetch the board, the log says why"
        else:
            text = "No trains on the board right now"
        self.empty_text.setText(text)

    # ---- commands ----

    def toggle_pause(self):
        if self.engine.paused:
            self.engine.resume()
        else:
            self.engine.pause()
        self.refresh_now_playing()

    def show_volume(self, value: int):
        self.volume_label.setText(f"{value}")
        self.mute_btn.setText("")
        if player.muted or value == 0:
            set_icon(self.mute_btn, "muted", "Unmute")
        else:
            set_icon(self.mute_btn, "volume", "Mute")
        self.mute_btn.setToolTip("Unmute" if player.muted else "Mute")

    def volume_moved(self, value: int):
        if player.muted:
            self.engine.set_muted(False)  # moving the slider is meant to be heard
        self.show_volume(value)
        # every change restarts the sound, so while dragging wait for the release
        if not self.volume.isSliderDown():
            self.apply_volume()

    def apply_volume(self):
        self.engine.set_volume(self.volume.value())

    def board_selected(self):
        if self.selecting:
            return
        rows = self.board_table.selectionModel().selectedRows()
        if rows and rows[0].row() < len(self.board_rows):
            self.select_train(self.board_rows[rows[0].row()]["no"])
        else:
            self.select_train(None)

    def queue_selected(self):
        if self.selecting:
            return
        rows = self.queue_table.selectionModel().selectedRows()
        if rows and rows[0].row() < len(self.queue_rows):
            self.select_train(self.queue_rows[rows[0].row()]["train_no"])
        else:
            self.select_train(None)

    def select_train(self, train_no: str | None):
        # the train's row on the board and every queue entry of it, a train
        # gone from both drops the selection
        self.selecting = True
        self.board_table.clearSelection()
        self.queue_table.clearSelection()
        found = False
        for i, row in enumerate(self.board_rows):
            if row["no"] == train_no:
                self.board_table.selectRow(i)
                found = True
        # selectRow on a single selection table would drop the others
        rows = (
            QItemSelectionModel.SelectionFlag.Select
            | QItemSelectionModel.SelectionFlag.Rows
        )
        for i, entry in enumerate(self.queue_rows):
            if entry["train_no"] == train_no:
                index = self.queue_table.model().index(i, 0)
                self.queue_table.selectionModel().select(index, rows)
                found = True
        self.selected_no = train_no if found else None
        self.selecting = False

    def play_clicked(self, train_no: str):
        playing = self.engine.now_playing
        if playing and playing["train_no"] == train_no:
            self.toggle_pause()  # its own button pauses and resumes, not restarts
        else:
            self.play_train(train_no)
            self.refresh_now_playing()

    def play_train(self, train_no: str):
        if not self.engine.announce(train_no):
            self.engine.log(f"{train_no}: nothing to announce")

    def pf_edited(self, item: QTableWidgetItem):
        if self.filling or item.column() != PF_COLUMN:
            return
        self.engine.set_pf(self.board_rows[item.row()]["no"], item.text())

    def open_settings(self):
        self.settings_page.load()
        self.pages.setCurrentWidget(self.settings_page)

    def close_settings(self):
        self.pages.setCurrentWidget(self.main_page)

    def pick_station(self, stn_code: str, stn_name: str):
        # picked on the map once the dashboard is up
        if stn_code != self.engine.stn_code:
            self.engine.set_station(stn_code, stn_name)
            self.show_station()

    # ---- log panel ----

    def toggle_log(self):
        self.show_log(self.log_view.isHidden())

    def show_log(self, visible: bool):
        self.log_view.setVisible(visible)
        self.last_log.setVisible(not visible)  # the panel shows it already
        found = icon("open" if visible else "closed")
        if found.isNull():
            self.log_btn.setText("Hide log" if visible else "Show log")
        else:
            self.log_btn.setIcon(found)
        if visible:
            bar = self.log_view.verticalScrollBar()
            bar.setValue(bar.maximum())
