import asyncio
import datetime

from PySide6.QtCore import QItemSelectionModel, QPointF, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QStaticText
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
    QStyledItemDelegate,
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
from .icons import icon, set_icon, tinted
from .settings import SettingsPage
from .spinner import Spinner, spinner_cell
from .stations import station_name
from .theme import current_theme

REFRESH_MS = 500  # progress bar and countdowns
TICKER_SPEED = 70  # px a second, faster when the text wouldn't end with the audio
TICKER_MS = 30  # the ticker's own redraw, REFRESH_MS would make it jump
LOG_HEIGHT = 180  # px, the log panel when it's open
LOG_LINES = 200  # same as engine.logs
QUEUE_WIDTH = 340  # px, the queue sidebar when it opens
DETAILS_WIDTH = 400  # px, the sidebar while it shows a train's details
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
TIME_COLUMNS = {6: "arr", 8: "dep"}  # Exp. arr, Exp. dep, double click to set them
PLAY_COLUMN = 11
QUEUE_COLUMNS = ["Train", "Stage", "Left", "Next"]
QUEUE_STAGE_COLUMN = 1
QUEUE_NEXT_COLUMN = 3  # countdown, redrawn every refresh
# the details timeline: arrival, the route line, the station, departure
ARR_COLUMN = 0
ROUTE_COLUMN = 1
STATION_COLUMN = 2
DEP_COLUMN = 3
DETAILS_COLUMNS = ["", "", "", ""]  # no header, it reads like a timeline
ROUTE_WIDTH = 32  # px, room for the train marker
PAD = 6  # px, above and below a halt's lines
LINE = 18  # px, a line of text
LABEL = 16  # px, the day label above the first halt of a day
VIA_HEIGHT = 26  # px, a station it runs through
GAP_HEIGHT = 30  # px, the "Show N stations" row
GAP_TRAIN_HEIGHT = 60  # px, the same with the train in it, room to place it
MARKER = 11  # px, radius of the circle the train sits in
TRAIN_SIZE = 14  # px, the train icon in it
LINE_FONTS = {  # px, bold, italic
    "normal": (13, False, False),
    "expected": (13, False, True),  # not run yet
    "bold": (13, True, False),  # where the train is
    "small": (11, False, False),
    "label": (10, True, False),
}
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


def mark_set(item: QTableWidgetItem):
    # bold, a platform or time set by hand
    font = item.font()
    font.setBold(True)
    item.setFont(font)
    item.setToolTip("Set by hand, clear it to use etrain.info's")


def exp_time_item(when, sch: str, set_by_hand: bool, now) -> QTableWidgetItem:
    # nothing to set where it starts or ends, the timetable says "--" there
    editable = sch != "--"
    tip = "Double click to set the expected time" if editable else ""
    item = table_item(timing.clock_text(when, now), tip, editable)
    if set_by_hand:
        mark_set(item)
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


def line_font(base: QFont, kind: str) -> QFont:
    size, bold, italic = LINE_FONTS[kind]
    font = QFont(base)
    font.setPixelSize(size)
    font.setBold(bold)
    font.setItalic(italic)
    return font


def time_lines(cell: dict, sch, late: int | None, theme: dict) -> tuple[list, str]:
    # scheduled on top, what it did or is expected to do under it: red when
    # late, green when early or on time. its date in the tooltip
    lines = [(f"{sch:%H:%M}" if sch else "", theme["muted"], "normal")]
    if cell["kind"] == "time":
        when = cell["time"]
        colour = theme["text"]
        if late is not None:
            colour = theme["late"] if late > 0 else theme["early"]
        text = f"{when:%H:%M} {timing.short_delay(late)}".strip()
        lines.append((text, colour, "normal" if cell["actual"] else "expected"))
        run = "Actual" if cell["actual"] else "Expected"
        return lines, f"{run}, {when.day} {when:%b}"
    if cell["kind"] in timing.RS_WORDS:
        lines.append((timing.RS_WORDS[cell["kind"]], theme["late"], "normal"))
    elif not sch:
        return [], ""  # the arrival where it starts, the departure where it ends
    return lines, ""


def route_rows(stops: list[dict], start: datetime.date | None) -> list[dict]:
    # one row per halt, before it a gap row and the stations it runs through
    # on the way there. top and bottom: is the line above / below the station
    # run already, None where the route ends. dot: px from the row's top
    points = []  # every station in order
    for stop in stops:
        points.extend(stop["gap"])
        points.append(stop)
    run_after = {id(stn): nxt["passed"] for stn, nxt in zip(points, points[1:])}
    rows = []
    day = None
    for i, stop in enumerate(stops):
        # the first halt of each day of the run says which day it is
        when = stop["sch_arr"] or stop["sch_dep"]
        label = ""
        if when and start and when.date() != day:
            day = when.date()
            label = f"DAY {(day - start).days + 1} · {day.day} {day:%b}".upper()
        if stop["gap"]:
            train_in = any(stn["here"] for stn in stop["gap"])
            fraction = stop["fraction"]
            if train_in and fraction is None:
                fraction = 0.5  # somewhere in there, no distances to say where
            rows.append(
                {
                    "kind": "gap",
                    "halt": stop["index"],
                    "count": len(stop["gap"]),
                    "run": stop["passed"],  # folded, the whole gap is one line
                    "run_first": stop["gap"][0]["passed"],  # unfolded, up to the first
                    "fraction": fraction if train_in else None,
                }
            )
            for stn in stop["gap"]:
                rows.append(
                    {
                        "kind": "via",
                        "halt": stop["index"],
                        "stn": stn,
                        "top": stn["passed"],
                        "bottom": run_after[id(stn)],
                        "dot": VIA_HEIGHT / 2,
                    }
                )
        rows.append(
            {
                "kind": "stop",
                "halt": stop["index"],
                "stn": stop,
                "top": stop["passed"] if i else None,
                "bottom": run_after.get(id(stop)),
                "label": label,
                "dot": PAD + (LABEL if label else 0) + LINE / 2,  # by the name
                "height": PAD * 2 + (LABEL if label else 0) + LINE * 2,
            }
        )
    return rows


class Ticker(QLabel):
    # the announcement's text running right to left once while it plays, placed
    # by player.position() so it stops with a pause and goes on with the audio
    def __init__(self):
        super().__init__()
        self.setObjectName("detail")  # its font from the stylesheet
        self.setSizePolicy(FIT_WIDTH, QSizePolicy.Policy.Fixed)
        self.entry = None  # what's playing, engine makes a new dict each play
        self.static = QStaticText()  # laid out once, not every frame
        self.text_width = 0
        self.speed = TICKER_SPEED
        self.timer = QTimer(self, interval=TICKER_MS)
        self.timer.timeout.connect(self.update)

    def sizeHint(self):
        return QSize(0, self.fontMetrics().height())

    def minimumSizeHint(self):
        return self.sizeHint()

    def show_entry(self, entry: dict | None):
        if entry is self.entry:
            return
        self.entry = entry
        if entry and entry["text"]:
            self.static = QStaticText(entry["text"])
            self.static.setTextFormat(Qt.TextFormat.PlainText)
            self.text_width = self.fontMetrics().horizontalAdvance(entry["text"])
            # in from the right and off the left by the time the audio ends
            distance = self.width() + self.text_width
            seconds = entry["seconds"]
            self.speed = max(TICKER_SPEED, distance / seconds) if seconds else 0
            self.timer.start()
        else:
            self.timer.stop()
        self.update()

    def paintEvent(self, event):
        if not self.entry or not self.entry["text"] or not self.speed:
            return
        x = self.width() - player.position() / 1000 * self.speed
        if x + self.text_width <= 0:
            return  # done, the row stays empty till the next one
        painter = QPainter(self)
        painter.setFont(self.font())
        painter.setPen(QColor(current_theme()["muted"]))
        top = (self.height() - self.fontMetrics().height()) / 2
        painter.drawStaticText(QPointF(x, top), self.static)


class LinesDelegate(QStyledItemDelegate):
    # a cell's lines of text, each with its own colour and font, from the
    # item's UserRole: {"lines": [(text, colour, LINE_FONTS kind)], "top": px}
    def paint(self, painter: QPainter, option, index):
        data = index.data(Qt.ItemDataRole.UserRole)
        if not data:
            super().paint(painter, option, index)  # the gap rows
            return
        painter.save()
        rect = option.rect
        y = rect.top() + data["top"]
        for text, colour, kind in data["lines"]:
            font = line_font(option.font, kind)
            height = LABEL if kind == "label" else LINE
            box = QRect(rect.left() + 4, y, rect.width() - 8, height)
            text = QFontMetrics(font).elidedText(
                text, Qt.TextElideMode.ElideRight, box.width()
            )
            painter.setFont(font)
            painter.setPen(QColor(colour))
            painter.drawText(
                box, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text
            )
            y += height
        painter.restore()

    def sizeHint(self, option, index):
        # the arrival and departure columns are as wide as their longest line
        data = index.data(Qt.ItemDataRole.UserRole)
        if not data:
            return super().sizeHint(option, index)
        width = max(
            (
                QFontMetrics(line_font(option.font, kind)).horizontalAdvance(text)
                for text, _, kind in data["lines"]
            ),
            default=0,
        )
        return QSize(width + 8, LINE)


class RouteDelegate(QStyledItemDelegate):
    # the route line down the details table, run in the accent colour, a circle
    # for each station and the train where it is
    def __init__(self, dashboard):
        super().__init__()
        self.dashboard = dashboard

    def paint(self, painter: QPainter, option, index):
        super().paint(painter, option, index)
        rows = self.dashboard.route_rows
        if index.row() >= len(rows):
            return
        row = rows[index.row()]
        theme = current_theme()
        colours = {True: QColor(theme["accent"]), False: QColor(theme["rail"])}
        rect = option.rect
        x = rect.center().x() + 0.5
        top, bottom = rect.top(), rect.bottom() + 1
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        def line(y1: float, y2: float, run: bool):
            painter.setPen(QPen(colours[run], 2))
            painter.drawLine(QPointF(x, y1), QPointF(x, y2))

        train_y = None
        if row["kind"] == "gap":
            if row["halt"] in self.dashboard.open_gaps:
                line(top, bottom, row["run_first"])
            elif row["fraction"] is not None:
                room = MARKER + 3  # the marker stays inside the row
                train_y = top + room + row["fraction"] * (bottom - top - 2 * room)
                line(top, train_y, True)
                line(train_y, bottom, False)
            else:
                line(top, bottom, row["run"])
        else:
            stn = row["stn"]
            mid = top + row["dot"]
            if row["top"] is not None:
                line(top, mid, row["top"])
            if row["bottom"] is not None:
                line(mid, bottom, row["bottom"])
            radius = 5 if row["kind"] == "stop" else 3
            painter.setPen(QPen(colours[stn["passed"]], 2))
            painter.setBrush(colours[True] if stn["passed"] else QColor(theme["card"]))
            painter.drawEllipse(QPointF(x, mid), radius, radius)
            if stn["here"]:
                train_y = mid
        if train_y is not None:
            # the train in an accent circle, a ring of the card's colour keeps
            # the line off it
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme["card"]))
            painter.drawEllipse(QPointF(x, train_y), MARKER + 3, MARKER + 3)
            painter.setBrush(QColor(theme["accent"]))
            painter.drawEllipse(QPointF(x, train_y), MARKER, MARKER)
            ratio = painter.device().devicePixelRatioF()
            pixmap = tinted("train", theme["accent_text"], TRAIN_SIZE, ratio)
            painter.drawPixmap(
                QPointF(x - TRAIN_SIZE / 2, train_y - TRAIN_SIZE / 2), pixmap
            )
        painter.restore()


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
        self.details_no: str | None = None  # train the details panel shows
        self.details: dict | None = None  # its last running status, see merge_details
        self.details_task: asyncio.Future | None = None  # the one being fetched
        self.route_rows: list[dict] = []  # route row in each details table row
        self.open_gaps: set[str] = set()  # gaps unfolded, by the halt after them

        # station, fetching, queue and settings
        self.station = QLabel(objectName="title")
        back_btn = QPushButton("Back", objectName="secondary")
        back_btn.setToolTip("Back to the station map")
        back_btn.setIcon(icon("back"))
        back_btn.setIconSize(ICON_SIZE)
        back_btn.clicked.connect(lambda: self.on_back())
        self.stop_btn = QPushButton("Stop", objectName="secondary")
        self.stop_btn.setIconSize(ICON_SIZE)
        self.stop_btn.clicked.connect(self.toggle_stop)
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
        top.addWidget(back_btn)
        top.addWidget(self.station)
        top.addWidget(self.stop_btn)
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
        self.ticker = Ticker()
        layout.addWidget(self.ticker)

        # the whole board, the queue in a sidebar next to it
        board_card, layout = card_with_header("Trains")
        self.board_table = make_table(BOARD_COLUMNS, BOARD_NAME_COLUMN)
        self.board_table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked)
        self.board_table.horizontalHeader().setSectionResizeMode(
            PLAY_COLUMN, QHeaderView.ResizeMode.Fixed
        )
        self.board_table.setColumnWidth(PLAY_COLUMN, 36)
        self.board_table.itemChanged.connect(self.cell_edited)
        self.board_table.itemSelectionChanged.connect(self.board_selected)
        self.board_table.cellDoubleClicked.connect(self.board_double_clicked)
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

        # a train's position and schedule, in the queue's place while it's open
        self.details_title = QLabel(objectName="heading")
        self.details_title.setSizePolicy(FIT_WIDTH, QSizePolicy.Policy.Preferred)
        self.details_spinner = Spinner()
        self.details_spinner.hide()
        refresh_btn = icon_button("fetch", "Refresh where it is", "Refresh")
        refresh_btn.clicked.connect(lambda: self.load_details())
        close_btn = icon_button("close", "Close, back to the queue", "Close")
        close_btn.clicked.connect(self.close_details)
        self.details_banner = QLabel(objectName="detail", wordWrap=True)
        self.details_note = QLabel(objectName="detail", wordWrap=True)
        self.details_note.hide()
        self.details_table = make_table(DETAILS_COLUMNS, STATION_COLUMN)
        self.details_table.horizontalHeader().hide()
        self.details_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        # by row, it can't scroll to a row among hidden ones and short gap rows
        self.details_table.setVerticalScrollMode(
            QAbstractItemView.ScrollMode.ScrollPerPixel
        )
        self.details_table.horizontalHeader().setSectionResizeMode(
            ROUTE_COLUMN, QHeaderView.ResizeMode.Fixed
        )
        self.details_table.setColumnWidth(ROUTE_COLUMN, ROUTE_WIDTH)
        self.route_delegate = RouteDelegate(self)  # the table doesn't keep it alive
        self.details_table.setItemDelegateForColumn(ROUTE_COLUMN, self.route_delegate)
        self.lines_delegate = LinesDelegate()
        for col in (ARR_COLUMN, STATION_COLUMN, DEP_COLUMN):
            self.details_table.setItemDelegateForColumn(col, self.lines_delegate)
        self.details_table.cellClicked.connect(self.details_clicked)
        self.details_card = QFrame(objectName="card")
        header = QHBoxLayout()
        header.addWidget(self.details_title, 1)
        header.addWidget(self.details_spinner)
        header.addWidget(refresh_btn)
        header.addWidget(close_btn)
        layout = QVBoxLayout(self.details_card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        layout.addLayout(header)
        layout.addWidget(self.details_banner)
        layout.addWidget(self.details_note)
        layout.addWidget(self.details_table)

        self.side_pages = QStackedWidget()
        self.side_pages.addWidget(self.queue_card)
        self.side_pages.addWidget(self.details_card)

        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(12)
        self.split.addWidget(board_card)
        self.split.addWidget(self.side_pages)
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
        self.show_stopped()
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
            if kind == "fetching" and not data and self.details_no:
                self.load_details()  # where it is now, with the board
        elif kind == "muted":
            self.show_volume(self.volume.value())
        elif kind == "stopped":
            self.show_stopped()
            self.refresh()

    def show_stopped(self):
        if self.engine.stopped:
            self.stop_btn.setText("Start")
            self.stop_btn.setIcon(icon("play"))
            self.stop_btn.setToolTip("Start the announcements again")
        else:
            self.stop_btn.setText("Stop")
            self.stop_btn.setIcon(icon("stop"))
            self.stop_btn.setToolTip("Stop the announcements")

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
            return  # a platform or time is being typed, closeEditor redraws after
        now = datetime.datetime.now()
        self.filling = True
        self.selecting = True  # select_train puts the selection back after
        self.board_rows = rows
        self.play_buttons = {}
        table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            pf = table_item(row["pf"], "Double click to set the platform", True)
            if row["pf_set"]:
                mark_set(pf)
            values = [
                table_item(row["no"]),
                table_item(row["name"]),
                table_item(row["src"], self.station_tip(row["src"])),
                table_item(row["dest"], self.station_tip(row["dest"])),
                pf,
                table_item(row["sch_arr"] if row["sch_arr"] != "--" else "–"),
                exp_time_item(row["exp_arr"], row["sch_arr"], row["arr_set"], now),
                table_item(row["sch_dep"] if row["sch_dep"] != "--" else "–"),
                exp_time_item(row["exp_dep"], row["sch_dep"], row["dep_set"], now),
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
        if visible:
            self.details_no = None  # the queue takes the details' place
            self.side_pages.setCurrentWidget(self.queue_card)
        self.side_pages.setVisible(visible)
        if visible:
            self.set_side_width(QUEUE_WIDTH)

    def set_side_width(self, width: int):
        total = sum(self.split.sizes())
        self.split.setSizes([max(0, total - width), width])

    # ---- redrawn every REFRESH_MS ----

    def refresh(self):
        self.refresh_now_playing()
        self.refresh_queue_times()
        self.refresh_fetch()

    def refresh_now_playing(self):
        engine = self.engine
        entry = engine.now_playing
        self.ticker.show_entry(entry)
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
            if engine.stopped:
                state, text = "STOPPED", "Announcements stopped"
            elif engine.paused:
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
        self.fetch_btn.setEnabled(not engine.fetching and not engine.stopped)
        if engine.stopped:
            self.fetch_status.setText("Stopped")
        elif engine.fetching:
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
        waiting = not engine.stopped and (engine.fetching or engine.next_fetch is None)
        self.empty_spinner.setVisible(waiting)
        if engine.stopped:
            text = "Announcements stopped"
        elif waiting:
            text = "Fetching trains…"
        elif engine.fetch_failed:
            text = "Couldn't fetch the board, the log says why"
        else:
            text = "No trains on the board right now"
        self.empty_text.setText(text)

    # ---- commands ----

    def toggle_stop(self):
        engine = self.engine
        if engine.stopped:
            engine.set_station(engine.stn_code, engine.stn_name)
        else:
            engine.stop()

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

    def cell_edited(self, item: QTableWidgetItem):
        if self.filling or item.column() not in (PF_COLUMN, *TIME_COLUMNS):
            return
        train_no = self.board_rows[item.row()]["no"]
        if item.column() == PF_COLUMN:
            self.engine.set_pf(train_no, item.text())
            return
        # the date after the time, "18:05 (4 Dec)", is worked out again
        text = item.text().split("(")[0]
        self.engine.set_time(train_no, TIME_COLUMNS[item.column()], text)

    def open_settings(self):
        self.settings_page.load()
        self.pages.setCurrentWidget(self.settings_page)

    def close_settings(self):
        self.pages.setCurrentWidget(self.main_page)

    def pick_station(self, stn_code: str, stn_name: str):
        # picked on the map once the dashboard is up, stopped it starts again
        if stn_code != self.engine.stn_code or self.engine.stopped:
            self.engine.set_station(stn_code, stn_name)
            self.show_station()
            if self.details_no:
                self.close_details()  # its train isn't on this board

    # ---- train details ----

    def board_double_clicked(self, row: int, col: int):
        if col in (PF_COLUMN, PLAY_COLUMN) or row >= len(self.board_rows):
            return  # the platform is edited there, play has its button
        item = self.board_table.item(row, col)
        if col in TIME_COLUMNS and item.flags() & Qt.ItemFlag.ItemIsEditable:
            return  # the expected time is edited there
        self.open_details(self.board_rows[row]["no"])

    def open_details(self, train_no: str):
        new = train_no != self.details_no
        if new:
            self.details_no = train_no
            self.details = None
            self.open_gaps = set()
            self.route_rows = []
            self.details_table.setRowCount(0)
            name = next(r["name"] for r in self.board_rows if r["no"] == train_no)
            self.details_title.setText(f"{train_no}  {name}")
            self.details_banner.setText("Fetching where it is…")
            self.show_note("")
        # the queue button shows off, pressing it brings the queue back
        self.queue_btn.blockSignals(True)
        self.queue_btn.setChecked(False)
        self.queue_btn.blockSignals(False)
        self.side_pages.setCurrentWidget(self.details_card)
        self.side_pages.show()
        self.set_side_width(DETAILS_WIDTH)
        self.load_details(new)

    def close_details(self):
        if self.queue_btn.isChecked():
            self.show_queue_panel(True)
        else:
            self.queue_btn.setChecked(True)  # shows the queue

    def load_details(self, new: bool = False):
        if self.details_task and not self.details_task.done() and not new:
            return  # the last one is still on its way
        self.details_task = asyncio.ensure_future(self.fetch_details(self.details_no))

    async def fetch_details(self, train_no: str):
        self.details_spinner.show()
        try:
            details = await self.engine.train_details(train_no)
        finally:
            if self.details_task is asyncio.current_task():
                self.details_spinner.hide()
        if train_no != self.details_no:
            return  # closed, or another train opened meanwhile
        if details:
            first = self.details is None
            self.details = details
            self.show_details(first)
        elif not any(row["no"] == train_no for row in self.board_rows):
            self.show_note("Not on the board any more")
        else:
            self.show_note("Couldn't fetch where it is, the log says why")

    def show_details(self, first: bool):
        details = self.details
        table = self.details_table
        theme = current_theme()
        self.details_banner.setText(
            details["banner"] or "No running status for this train"
        )
        self.show_note("")
        self.route_rows = route_rows(details["stops"], details["start"])
        table.setRowCount(len(self.route_rows))
        for i, row in enumerate(self.route_rows):
            items = [table_item("") for _ in DETAILS_COLUMNS]
            if row["kind"] == "gap":
                items[STATION_COLUMN].setForeground(QColor(theme["muted"]))
                items[STATION_COLUMN].setToolTip("Click to show or hide them")
            elif row["kind"] == "via":
                stn = row["stn"]
                table.setRowHeight(i, VIA_HEIGHT)
                top = (VIA_HEIGHT - LINE) // 2
                name = stn["name"].title()
                kind = "bold" if stn["here"] else "small"
                colour = theme["text"] if stn["here"] else theme["muted"]
                self.set_lines(items[STATION_COLUMN], [(name, colour, kind)], top)
                items[STATION_COLUMN].setToolTip(name)
                if stn["arr"]["kind"] == "time":
                    when = stn["arr"]["time"]
                    line = (f"{when:%H:%M}", theme["text"], "normal")
                    self.set_lines(items[ARR_COLUMN], [line], top)
                    items[ARR_COLUMN].setToolTip(f"Actual, {when.day} {when:%b}")
            else:
                stop = row["stn"]
                table.setRowHeight(i, row["height"])
                stn = self.stations.get(stop["code"])
                name = station_name(stn) if stn else stop["name"].title()
                colour = theme["muted"] if stop["passed"] else theme["text"]
                lines = []
                if row["label"]:
                    lines.append((row["label"], theme["muted"], "label"))
                lines.append((name, colour, "bold" if stop["here"] else "normal"))
                pf = f"PF {stop['pf']}" if stop["pf"] else ""
                lines.append((pf, theme["muted"], "small"))
                self.set_lines(items[STATION_COLUMN], lines, PAD)
                tip = f"{name} ({stop['code']})" if stop["code"] else name
                items[STATION_COLUMN].setToolTip(tip)  # cut short when it's long
                top = PAD + (LABEL if row["label"] else 0)  # level with the name
                for col, cell, sch, late in (
                    (ARR_COLUMN, stop["arr"], stop["sch_arr"], stop["arr_late"]),
                    (DEP_COLUMN, stop["dep"], stop["sch_dep"], stop["dep_late"]),
                ):
                    lines, tip = time_lines(cell, sch, late, theme)
                    self.set_lines(items[col], lines, top)
                    items[col].setToolTip(tip)
            for col, item in enumerate(items):
                table.setItem(i, col, item)
        self.show_gaps()
        table.resizeColumnsToContents()
        if first:
            # once the table has laid the rows out, or it has nowhere to go
            QTimer.singleShot(0, self.scroll_to_train)

    def set_lines(self, item: QTableWidgetItem, lines: list, top: int):
        item.setData(Qt.ItemDataRole.UserRole, {"lines": lines, "top": top})

    def show_note(self, text: str):
        self.details_note.setText(text)
        self.details_note.setVisible(bool(text))

    def show_gaps(self):
        # folded gaps hide their stations, the chevron says which way it goes
        table = self.details_table
        for i, row in enumerate(self.route_rows):
            folded = row["halt"] not in self.open_gaps
            if row["kind"] == "via":
                table.setRowHidden(i, folded)
            elif row["kind"] == "gap":
                train_in = folded and row["fraction"] is not None
                table.setRowHeight(i, GAP_TRAIN_HEIGHT if train_in else GAP_HEIGHT)
                count = row["count"]
                text = f"{'Show' if folded else 'Hide'} {count} station"
                item = table.item(i, STATION_COLUMN)
                item.setText(text + ("s" if count > 1 else ""))
                item.setIcon(icon("closed" if folded else "open"))
        table.viewport().update()  # the route line changes too

    def scroll_to_train(self):
        # the scroll bar only learns how far it goes once the rows are laid out
        self.details_table.updateGeometries()
        for i, row in enumerate(self.route_rows):
            if self.details_table.isRowHidden(i):
                continue  # in a folded gap, the gap row has it
            at_gap = row["kind"] == "gap" and row["fraction"] is not None
            folded = row["halt"] not in self.open_gaps
            if (at_gap and folded) or (row["kind"] != "gap" and row["stn"]["here"]):
                item = self.details_table.item(i, STATION_COLUMN)
                self.details_table.scrollToItem(
                    item, QAbstractItemView.ScrollHint.PositionAtCenter
                )
                return

    def details_clicked(self, row: int, col: int):
        if row >= len(self.route_rows) or self.route_rows[row]["kind"] != "gap":
            return
        halt = self.route_rows[row]["halt"]
        if halt in self.open_gaps:
            self.open_gaps.discard(halt)
        else:
            self.open_gaps.add(halt)
        self.show_gaps()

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
