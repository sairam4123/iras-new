import copy

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from iras import build, settings
from iras.engine import Engine

from .about import brand_mark
from .icons import icon, set_icon

# section -> the settings it shows, Restore defaults puts back only these
SECTIONS = {
    "Board": ["ignored_trains", "fetch_every"],
    "Announcements": ["stages", "coach_pos_stages"],
    "Languages": ["languages", "lang_gap", "speed"],
    "Sounds": ["intros"],
}
LANGUAGE_NAMES = {"ta": "Tamil", "hi": "Hindi", "en": "English"}
INTRO_NAMES = {"train": "Train announcements", "coach_pos": "Coach positions"}
STAGE_COLUMNS = ["Stage", "Priority", "Plays", "Gap", "Repeat", "Age", "Coach pos"]
# column -> what its header says on hover
STAGE_TIPS = {
    "Priority": "Lower plays first",
    "Plays": "Times played on entering the stage",
    "Gap": "Seconds between those plays",
    "Repeat": "Announced again this often while the stage lasts",
    "Age": "Waiting this long to play moves it up a priority",
    "Coach pos": "The coach positions are announced too",
}
STAGE_WIDTHS = {"Priority": 82, "Plays": 82, "Gap": 112, "Repeat": 112, "Age": 112}
STAGE_ROW_HEIGHT = 44  # px
SECTION_GAP = 20  # px between the headings of a page
LANGUAGE_LIST_WIDTH = 280  # px, the move buttons sit right next to it
SMALL_ICON = QSize(14, 14)


def stage_name(stage: str) -> str:
    # arrival_shortly_middle -> Arrival shortly (middle)
    words = stage.split("_")
    if words[-1] == "middle":
        return " ".join(words[:-1]).capitalize() + " (middle)"
    return " ".join(words).capitalize()


def heading(text: str, tip: str = "") -> QHBoxLayout:
    # the explanation sits behind the info icon, shown on hover or on a click
    row = QHBoxLayout()
    row.setSpacing(6)
    row.addWidget(QLabel(text, objectName="heading"))
    if tip:
        tip = f"<p>{tip}</p>"  # rich text, so a long tip wraps
        info = small_button("info", tip, "Help")
        info.clicked.connect(lambda: QToolTip.showText(QCursor.pos(), tip, info))
        row.addWidget(info)
    row.addStretch()
    return row


def cell(widget: QWidget) -> QWidget:
    # a table gives a cell widget the whole cell, this leaves room after it
    # and keeps it at its own height
    box = QWidget()
    layout = QHBoxLayout(box)
    layout.setContentsMargins(0, 0, 10, 0)
    layout.addWidget(widget)
    return box


def spin_box(low: int, high: int, value: int, suffix="", step=1) -> QSpinBox:
    box = QSpinBox(minimum=low, maximum=high, singleStep=step, suffix=suffix)
    box.setValue(value)
    return box


def form_layout() -> QFormLayout:
    form = QFormLayout()
    # spin boxes as wide as their numbers, not the whole page
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
    # macOS centres a form and right aligns its labels, these line up under
    # the heading instead
    form.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
    return form


def small_button(name: str, tip: str, text: str) -> QToolButton:
    btn = QToolButton(objectName="zoom", toolTip=tip)
    btn.setIconSize(SMALL_ICON)
    set_icon(btn, name, text)
    return btn


class SettingsPage(QWidget):
    # edits stay in self.values until Save, then the engine applies and saves them

    def __init__(self, engine: Engine, on_back):
        super().__init__()
        self.engine = engine
        self.on_back = on_back  # shows the dashboard again
        self.values: dict = {}
        self.asking = None  # the unsaved changes question, while it's up

        title = QLabel("Settings", objectName="title")
        back_btn = QPushButton("Back", objectName="secondary")
        back_btn.setIconSize(QSize(16, 16))  # as the dashboard's buttons
        found = icon("back")
        if found.isNull():
            back_btn.setText("Back")  # no icon on this system
        else:
            back_btn.setIcon(found)
        back_btn.clicked.connect(self.back_clicked)
        top = QHBoxLayout()
        top.setSpacing(10)
        top.addWidget(brand_mark())
        top.addSpacing(8)
        top.addWidget(back_btn)
        top.addWidget(title)
        top.addStretch()

        self.section_list = QListWidget(objectName="results")
        self.section_list.addItems(list(SECTIONS))
        self.section_list.setFixedWidth(180)
        self.sections = QStackedWidget()
        self.section_list.currentRowChanged.connect(self.sections.setCurrentIndex)
        side = QFrame(objectName="card")
        layout = QVBoxLayout(side)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addWidget(self.section_list)
        body = QFrame(objectName="card")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.addWidget(self.sections)
        middle = QHBoxLayout()
        middle.setSpacing(12)
        middle.addWidget(side)
        middle.addWidget(body, 1)

        self.status = QLabel(objectName="detail")
        restore_btn = QPushButton("Restore defaults", objectName="secondary")
        restore_btn.setToolTip("Put this section back to the defaults, then Save")
        restore_btn.clicked.connect(self.restore_defaults)
        self.save_btn = QPushButton("Save", objectName="primary")
        self.save_btn.clicked.connect(self.save)
        bottom = QHBoxLayout()
        bottom.setSpacing(10)
        bottom.addWidget(self.status)
        bottom.addStretch()
        bottom.addWidget(restore_btn)
        bottom.addWidget(self.save_btn)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        layout.addLayout(top)
        layout.addLayout(middle, 1)
        layout.addLayout(bottom)

    # ---- the draft ----

    def saved_values(self) -> dict:
        values = settings.current()
        return {key: values[key] for keys in SECTIONS.values() for key in keys}

    def load(self):
        # called each time the page opens, starts from what's saved
        self.values = self.saved_values()
        self.show_sections()
        self.section_list.setCurrentRow(max(0, self.section_list.currentRow()))
        self.status.setText("")
        self.edited()

    def edited(self):
        dirty = self.values != self.saved_values()
        self.save_btn.setEnabled(dirty)
        if dirty:
            self.status.setText("Unsaved changes")

    def save(self):
        self.engine.apply_settings(self.values)
        self.values = self.saved_values()  # what apply kept, in its own shape
        self.edited()
        self.status.setText("Saved")

    def restore_defaults(self):
        section = self.section_list.currentItem().text()
        defaults = copy.deepcopy(settings.DEFAULTS)  # edits mustn't reach these
        for key in SECTIONS[section]:
            self.values[key] = defaults[key]
        self.show_sections()
        self.edited()

    def back_clicked(self):
        if self.values == self.saved_values():
            self.on_back()
            return
        self.asking = QMessageBox(
            QMessageBox.Icon.Question,
            "Unsaved changes",
            "Save the changes to the settings?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            self,
        )
        self.asking.finished.connect(self.back_answered)
        self.asking.open()  # a sheet, doesn't block the loop like exec()

    def back_answered(self, answer: int):
        self.asking = None
        if answer == QMessageBox.StandardButton.Save:
            self.save()
        elif answer != QMessageBox.StandardButton.Discard:
            return  # cancelled, stay here
        self.on_back()

    def show_sections(self):
        # rebuilt from self.values on open and on Restore defaults
        while self.sections.count():
            section = self.sections.widget(0)
            self.sections.removeWidget(section)
            section.deleteLater()
        self.sections.addWidget(self.board_section())
        self.sections.addWidget(self.announcements_section())
        self.sections.addWidget(self.languages_section())
        self.sections.addWidget(self.sounds_section())
        self.sections.setCurrentIndex(max(0, self.section_list.currentRow()))

    def set_value(self, key: str, value):
        self.values[key] = value
        self.edited()

    # ---- Board ----

    def board_section(self) -> QWidget:
        section = QWidget()
        self.word_rows = QVBoxLayout()
        self.word_rows.setSpacing(4)
        self.new_word = QLineEdit(
            placeholderText="Add a word, like DEMU", objectName="search"
        )
        self.new_word.returnPressed.connect(self.add_word)
        add_btn = small_button("add", "Add", "Add")
        add_btn.clicked.connect(self.add_word)
        add_row = QHBoxLayout()
        add_row.setSpacing(6)
        add_row.addWidget(self.new_word, 1)
        add_row.addWidget(add_btn)

        fetch_every = spin_box(10, 600, self.values["fetch_every"], " s", 5)
        fetch_every.valueChanged.connect(lambda v: self.set_value("fetch_every", v))
        form = form_layout()
        form.addRow("Fetch every", fetch_every)

        layout = QVBoxLayout(section)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addLayout(
            heading(
                "Ignored trains",
                "Trains with any of these words in their name are left off the board.",
            )
        )
        layout.addLayout(self.word_rows)
        layout.addLayout(add_row)
        layout.addSpacing(SECTION_GAP)
        layout.addLayout(
            heading("Fetching", "How often the board is fetched from etrain.info.")
        )
        layout.addLayout(form)
        layout.addStretch()
        self.show_words()
        return section

    def show_words(self):
        while self.word_rows.count():
            row = self.word_rows.takeAt(0).widget()
            row.deleteLater()
        for word, on in self.values["ignored_trains"].items():
            row = QWidget()
            check = QCheckBox(word, checked=on)
            check.toggled.connect(lambda on, word=word: self.set_word(word, on))
            remove_btn = small_button("remove", f"Remove {word}", "Remove")
            remove_btn.clicked.connect(lambda _, word=word: self.remove_word(word))
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(check, 1)
            layout.addWidget(remove_btn)
            self.word_rows.addWidget(row)

    def set_word(self, word: str, on: bool):
        self.values["ignored_trains"][word] = on
        self.edited()

    def add_word(self):
        word = self.new_word.text().strip().upper()
        if word:
            self.values["ignored_trains"][word] = True  # added to be ignored
            self.new_word.clear()
            self.show_words()
            self.edited()

    def remove_word(self, word: str):
        self.values["ignored_trains"].pop(word, None)
        self.show_words()
        self.edited()

    # ---- Announcements ----

    def announcements_section(self) -> QWidget:
        section = QWidget()
        stages = self.values["stages"]
        table = QTableWidget(len(stages), len(STAGE_COLUMNS), objectName="table")
        table.setHorizontalHeaderLabels(STAGE_COLUMNS)
        for col, column in enumerate(STAGE_COLUMNS):
            table.horizontalHeaderItem(col).setToolTip(STAGE_TIPS.get(column, ""))
        table.verticalHeader().hide()
        table.verticalHeader().setDefaultSectionSize(STAGE_ROW_HEIGHT)
        table.setShowGrid(False)
        table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        header = table.horizontalHeader()
        header.setHighlightSections(False)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft)
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        # fitted to the contents the spin boxes cut off "never" and "420 s"
        for col, column in enumerate(STAGE_COLUMNS):
            if column in STAGE_WIDTHS:
                header.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
                table.setColumnWidth(col, STAGE_WIDTHS[column])
        for i, (name, stage) in enumerate(stages.items()):
            table.setCellWidget(i, 0, QLabel(stage_name(name)))
            boxes = [
                ("priority", spin_box(0, 20, stage["priority"])),
                ("plays", spin_box(1, 10, stage["plays"])),
                ("gap", spin_box(0, 3600, stage["gap"], " s", 5)),
                ("repeat", spin_box(0, 7200, stage["repeat"] or 0, " s", 30)),
                ("age", spin_box(0, 7200, stage.get("age") or 0, " s", 60)),
            ]
            for col, (field, box) in enumerate(boxes, start=1):
                if field in ("repeat", "age"):
                    box.setSpecialValueText("never")  # shown at 0
                box.valueChanged.connect(
                    lambda v, name=name, field=field: self.set_stage(name, field, v)
                )
                table.setCellWidget(i, col, cell(box))
            if name != "coach_pos":
                check = QCheckBox(checked=name in self.values["coach_pos_stages"])
                check.toggled.connect(
                    lambda on, name=name: self.set_coach_pos(name, on)
                )
                table.setCellWidget(i, len(boxes) + 1, cell(check))

        layout = QVBoxLayout(section)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addLayout(
            heading(
                "Stages",
                "<b>Priority</b>: lower plays first.<br>"
                "<b>Plays</b>: times played on entering the stage, Gap apart.<br>"
                "<b>Repeat</b>: announced again this often while the stage lasts."
                "<br><b>Age</b>: waiting this long to play moves it up a priority, "
                "again for each wait, up to 1.<br>"
                "<b>Coach pos</b>: the coach positions are announced too.<br>"
                "Trains already in the queue keep what they were queued with.",
            )
        )
        layout.addWidget(table, 1)
        return section

    def set_stage(self, name: str, field: str, value: int):
        if field in ("repeat", "age") and value == 0:
            value = None  # never
        self.values["stages"][name][field] = value
        self.edited()

    def set_coach_pos(self, name: str, on: bool):
        stages = set(self.values["coach_pos_stages"])
        if on:
            stages.add(name)
        else:
            stages.discard(name)
        self.set_value("coach_pos_stages", sorted(stages))

    # ---- Languages ----

    def languages_section(self) -> QWidget:
        section = QWidget()
        self.language_list = QListWidget(objectName="results")
        self.language_list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        spoken = self.values["languages"]
        for lang in spoken + [lang for lang in LANGUAGE_NAMES if lang not in spoken]:
            item = QListWidgetItem(LANGUAGE_NAMES[lang])
            item.setData(Qt.ItemDataRole.UserRole, lang)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if lang in spoken else Qt.CheckState.Unchecked
            )
            self.language_list.addItem(item)
        self.language_list.setFixedHeight(
            self.language_list.sizeHintForRow(0) * len(LANGUAGE_NAMES) + 8
        )
        self.language_list.setFixedWidth(LANGUAGE_LIST_WIDTH)
        self.language_list.itemChanged.connect(self.language_ticked)
        # a drag moves rows, the order is read once it's done, unless the list
        # was rebuilt by then
        language_list = self.language_list
        for signal in (
            language_list.model().rowsMoved,
            language_list.model().rowsInserted,
        ):
            signal.connect(
                lambda *_: QTimer.singleShot(0, language_list, self.languages_edited)
            )
        up_btn = small_button("up", "Move up", "Up")
        up_btn.clicked.connect(lambda: self.move_language(-1))
        down_btn = small_button("down", "Move down", "Down")
        down_btn.clicked.connect(lambda: self.move_language(1))
        buttons = QVBoxLayout()
        buttons.addWidget(up_btn)
        buttons.addWidget(down_btn)
        languages = QHBoxLayout()
        languages.addWidget(self.language_list, 0, Qt.AlignmentFlag.AlignTop)
        languages.addLayout(buttons)
        languages.setAlignment(buttons, Qt.AlignmentFlag.AlignTop)
        languages.addStretch()

        gap = spin_box(0, 5000, self.values["lang_gap"], " ms", 100)
        gap.setToolTip("Silence between one language and the next")
        gap.valueChanged.connect(lambda v: self.set_value("lang_gap", v))
        speed = QDoubleSpinBox(minimum=1, maximum=2, singleStep=0.05, suffix="×")
        speed.setToolTip("1× is as the voice speaks it")
        speed.setValue(self.values["speed"])
        speed.valueChanged.connect(lambda v: self.set_value("speed", round(v, 2)))
        form = form_layout()
        form.addRow("Pause between languages", gap)
        form.addRow("Speed", speed)

        layout = QVBoxLayout(section)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addLayout(
            heading(
                "Languages",
                "The ticked ones are spoken, top to bottom. Drag or use the "
                "arrows to reorder.",
            )
        )
        layout.addLayout(languages)
        layout.addSpacing(SECTION_GAP)
        layout.addLayout(
            heading(
                "Speech",
                "<b>Pause between languages</b>: silence between one language "
                "and the next.<br><b>Speed</b>: 1× is as the voice speaks it.",
            )
        )
        layout.addLayout(form)
        layout.addStretch()
        return section

    def move_language(self, step: int):
        row = self.language_list.currentRow()
        if row < 0 or not 0 <= row + step < self.language_list.count():
            return
        item = self.language_list.takeItem(row)
        self.language_list.insertItem(row + step, item)
        self.language_list.setCurrentRow(row + step)

    def spoken_languages(self) -> list[str]:
        items = [self.language_list.item(i) for i in range(self.language_list.count())]
        return [
            item.data(Qt.ItemDataRole.UserRole)
            for item in items
            if item.checkState() == Qt.CheckState.Checked
        ]

    def language_ticked(self, item: QListWidgetItem):
        if not self.spoken_languages():
            # one language at least, ticking it again comes back here
            item.setCheckState(Qt.CheckState.Checked)
            return
        self.languages_edited()

    def languages_edited(self):
        self.set_value("languages", self.spoken_languages())

    # ---- Sounds ----

    def sounds_section(self) -> QWidget:
        section = QWidget()
        layout = QVBoxLayout(section)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        files = build.intro_sound_files()
        for kind, (file, times, gain) in self.values["intros"].items():
            chime = QComboBox()
            chime.addItems(files)
            chime.setCurrentText(file)
            chime.currentTextChanged.connect(
                lambda v, kind=kind: self.set_intro(kind, 0, v)
            )
            times_box = spin_box(0, 5, times)
            times_box.setSpecialValueText("off")  # shown at 0
            times_box.valueChanged.connect(
                lambda v, kind=kind: self.set_intro(kind, 1, v)
            )
            gain_box = spin_box(-20, 20, gain, " dB")
            gain_box.valueChanged.connect(
                lambda v, kind=kind: self.set_intro(kind, 2, v)
            )
            form = form_layout()
            form.addRow("Chime", chime)
            form.addRow("Times played", times_box)
            form.addRow("Gain", gain_box)
            layout.addLayout(
                heading(
                    INTRO_NAMES.get(kind, kind),
                    "Chimes are the .wav and .mp3 files in announcers/sounds.",
                )
            )
            layout.addLayout(form)
            layout.addSpacing(SECTION_GAP)
        layout.addStretch()
        return section

    def set_intro(self, kind: str, index: int, value):
        self.values["intros"][kind][index] = value
        self.edited()
