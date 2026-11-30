import datetime

from PySide6.QtCore import Qt, QTimer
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
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from iras import player
from iras.build import TYPE_NAMES
from iras.engine import Engine
from iras.stages import STAGE_LABELS

from .stations import station_name

REFRESH_MS = 500  # progress bar and countdowns
LOG_HEIGHT = 180  # px, the log panel when it's open
LOG_LINES = 200  # same as engine.logs

TRAIN_COLUMNS = ["No.", "Name", "PF", "Time", "Stage"]
QUEUE_COLUMNS = ["Train", "Name", "Stage", "Left", "Next", "Repeats"]
NAME_COLUMN = 1  # the one that stretches, in both tables
NEXT_COLUMN = 4  # queue countdown, redrawn every refresh
# long names and log lines get cut instead of widening the window
FIT_WIDTH = QSizePolicy.Policy.Ignored


def mmss(seconds: float) -> str:
    seconds = int(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}"


def stage_label(stage: str) -> str:
    return STAGE_LABELS.get(stage, stage.upper())


def make_table(columns: list[str]) -> QTableWidget:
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
    header.setSectionResizeMode(NAME_COLUMN, QHeaderView.ResizeMode.Stretch)
    return table


def fill_row(table: QTableWidget, row: int, values: list[str]):
    for col, value in enumerate(values):
        table.setItem(row, col, QTableWidgetItem(value))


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


class Dashboard(QWidget):
    def __init__(self, engine: Engine, picker):
        super().__init__(objectName="dashboard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)  # for the background
        self.engine = engine
        self.picker = picker  # the station picker, shown again to change station
        self.train_rows: list[str] = []  # train no in each trains table row
        self.queue_rows: list[dict] = []  # queue entry in each queue table row

        # station and fetching
        self.station = QLabel(objectName="title")
        change_btn = QPushButton("Change station", objectName="secondary")
        change_btn.clicked.connect(self.change_station)
        self.fetch_status = QLabel(objectName="detail")
        # wide enough for every countdown, so the button doesn't shift each second
        self.fetch_status.setMinimumWidth(120)
        self.fetch_status.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.fetch_btn = QPushButton("Fetch now", objectName="secondary")
        self.fetch_btn.clicked.connect(engine.fetch_now)
        top = QHBoxLayout()
        top.setSpacing(10)
        top.addWidget(self.station)
        top.addWidget(change_btn)
        top.addStretch()
        top.addWidget(self.fetch_status)
        top.addWidget(self.fetch_btn)

        # now playing
        self.state = QLabel(objectName="state")
        self.playing = QLabel(objectName="playing")
        self.playing.setSizePolicy(FIT_WIDTH, QSizePolicy.Policy.Preferred)
        self.playing_detail = QLabel(objectName="detail")
        self.progress = QProgressBar(objectName="progress", textVisible=False)
        self.progress.setRange(0, 1000)
        self.elapsed = QLabel(objectName="detail")
        self.elapsed.setMinimumWidth(80)
        self.pause_btn = QPushButton("Pause", objectName="secondary")
        self.pause_btn.clicked.connect(self.toggle_pause)
        skip_btn = QPushButton("Skip", objectName="secondary")
        skip_btn.clicked.connect(engine.skip)
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(player.volume)
        self.volume.setFixedWidth(120)
        self.volume_label = QLabel(f"{player.volume}", objectName="detail")
        self.volume_label.setMinimumWidth(28)
        self.volume.valueChanged.connect(self.volume_moved)
        self.volume.sliderReleased.connect(self.apply_volume)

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
        row2.addWidget(QLabel("Volume", objectName="detail"))
        row2.addWidget(self.volume)
        row2.addWidget(self.volume_label)
        layout = QVBoxLayout(now_card)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(10)
        layout.addLayout(row1)
        layout.addLayout(row2)

        # trains and queue side by side
        self.announce_btn = QPushButton("Announce now", objectName="secondary")
        self.announce_btn.setEnabled(False)
        self.announce_btn.clicked.connect(self.announce_selected)
        trains_card, layout = card_with_header("Trains", self.announce_btn)
        self.trains_table = make_table(TRAIN_COLUMNS)
        self.trains_table.itemSelectionChanged.connect(
            lambda: self.announce_btn.setEnabled(self.selected_train() is not None)
        )
        self.trains_table.cellDoubleClicked.connect(lambda row, _: self.announce(row))
        layout.addWidget(self.trains_table)

        self.clear_btn = QPushButton("Clear", objectName="secondary")
        self.clear_btn.setEnabled(False)
        self.clear_btn.clicked.connect(engine.clear_queue)
        queue_card, layout = card_with_header("Queue", self.clear_btn)
        self.queue_table = make_table(QUEUE_COLUMNS)
        self.queue_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        layout.addWidget(self.queue_table)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(12)
        split.addWidget(trains_card)
        split.addWidget(queue_card)

        # log, collapsed it shows only the last line
        self.log_btn = QToolButton(objectName="toggle")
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

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        layout.addLayout(top)
        layout.addWidget(now_card)
        layout.addWidget(split, 1)
        layout.addWidget(log_card)

        self.timer = QTimer(self)
        self.timer.setInterval(REFRESH_MS)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()

        engine.listeners.append(self.on_event)
        self.show_station()
        self.show_trains(engine.trains)
        self.show_queue(engine.queue_list())
        self.refresh()

    # ---- engine events, they come in on the same loop as the window ----

    def on_event(self, kind: str, data):
        if kind == "log":
            self.log_view.appendPlainText(data)
            self.last_log.setText(data)
        elif kind == "trains":
            self.show_trains(data)
        elif kind == "queue":
            self.show_queue(data)
        elif kind in ("now_playing", "fetching"):
            self.refresh()

    def show_station(self):
        stn = self.picker.stations.get(self.engine.stn_code)
        name = station_name(stn) if stn else self.engine.stn_name.title()
        self.station.setText(f"{name} ({self.engine.stn_code})")
        self.setWindowTitle(f"IRAS · {name}")

    def show_trains(self, trains: dict[str, dict]):
        selected = self.selected_train()
        rows = sorted(trains.values(), key=lambda t: t["time"])
        self.train_rows = [train["no"] for train in rows]
        self.trains_table.setRowCount(len(rows))
        for row, train in enumerate(rows):
            fill_row(
                self.trains_table,
                row,
                [
                    train["no"],
                    train["name"],
                    train["pf"],
                    f"{train['time']:%H:%M}",
                    stage_label(TYPE_NAMES[train["stage"]]),
                ],
            )
        # the table is rebuilt on every fetch, keep the same train selected
        if selected in self.train_rows:
            self.trains_table.selectRow(self.train_rows.index(selected))
        else:
            self.trains_table.clearSelection()

    def show_queue(self, entries: list[dict]):
        self.queue_rows = entries
        self.queue_table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            repeat = f"every {mmss(entry['repeat'])}" if entry["repeat"] else "–"
            fill_row(
                self.queue_table,
                row,
                [
                    entry["train_no"],
                    entry["name"],
                    stage_label(entry["stage"]),
                    str(entry["plays_left"]),
                    "",  # filled by refresh_queue_times
                    repeat,
                ],
            )
        self.clear_btn.setEnabled(bool(entries))
        self.refresh_queue_times()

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
            else:
                nxt = min(
                    engine.queue.values(), key=lambda e: (e["next_play"], e["priority"])
                )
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
        self.pause_btn.setText("Resume" if engine.paused else "Pause")

    def refresh_queue_times(self):
        now = datetime.datetime.now()
        playing = self.engine.now_playing
        playing_key = playing["key"] if playing else None
        for row, entry in enumerate(self.queue_rows):
            wait = (entry["next_play"] - now).total_seconds()
            if entry["key"] == playing_key:
                text = "playing"
            elif wait <= 0:
                text = "now"
            else:
                text = mmss(wait)
            self.queue_table.item(row, NEXT_COLUMN).setText(text)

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

    # ---- commands ----

    def toggle_pause(self):
        if self.engine.paused:
            self.engine.resume()
        else:
            self.engine.pause()
        self.refresh_now_playing()

    def volume_moved(self, value: int):
        self.volume_label.setText(f"{value}")
        # every change restarts the sound, so while dragging wait for the release
        if not self.volume.isSliderDown():
            self.apply_volume()

    def apply_volume(self):
        self.engine.set_volume(self.volume.value())

    def selected_train(self) -> str | None:
        rows = self.trains_table.selectionModel().selectedRows()
        if not rows or rows[0].row() >= len(self.train_rows):
            return None
        return self.train_rows[rows[0].row()]

    def announce(self, row: int):
        train_no = self.train_rows[row]
        if not self.engine.announce(train_no):
            self.engine.log(f"{train_no}: nothing to announce")

    def announce_selected(self):
        train_no = self.selected_train()
        if train_no:
            self.announce(self.train_rows.index(train_no))

    def change_station(self):
        self.picker.show()
        self.picker.raise_()
        self.picker.activateWindow()

    def pick_station(self, stn_code: str, stn_name: str):
        # the picker calls this once the dashboard is up
        self.picker.close()
        if stn_code != self.engine.stn_code:
            self.engine.set_station(stn_code, stn_name)
            self.show_station()
        self.raise_()
        self.activateWindow()

    # ---- log panel ----

    def toggle_log(self):
        self.show_log(self.log_view.isHidden())

    def show_log(self, visible: bool):
        self.log_view.setVisible(visible)
        self.last_log.setVisible(not visible)  # the panel shows it already
        self.log_btn.setText("▾  Log" if visible else "▸  Log")
        if visible:
            bar = self.log_view.verticalScrollBar()
            bar.setValue(bar.maximum())

    def closeEvent(self, event):
        self.picker.close()  # it's the last window otherwise, and the app stays up
        super().closeEvent(event)
