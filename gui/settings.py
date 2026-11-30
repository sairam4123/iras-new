from PySide6.QtCore import QSize
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from iras import settings
from iras.engine import Engine

from .icons import set_icon


class SettingsDialog(QDialog):
    # changes stay here until Done, then the engine saves them and fetches again

    def __init__(self, parent: QWidget, engine: Engine):
        super().__init__(parent)
        self.engine = engine
        self.words = dict(settings.IGNORED_TRAINS)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(380)

        self.word_rows = QVBoxLayout()
        self.word_rows.setSpacing(4)
        self.new_word = QLineEdit(
            placeholderText="Add a word, like DEMU", objectName="search"
        )
        self.new_word.returnPressed.connect(self.add_word)
        add_btn = QToolButton(objectName="zoom", toolTip="Add")
        add_btn.setIconSize(QSize(14, 14))
        set_icon(add_btn, "add", "+")
        add_btn.clicked.connect(self.add_word)
        add_row = QHBoxLayout()
        add_row.setSpacing(6)
        add_row.addWidget(self.new_word, 1)
        add_row.addWidget(add_btn)

        done_btn = QPushButton("Done", objectName="primary")
        done_btn.setDefault(False)  # Enter in the word box adds, it doesn't close
        done_btn.setAutoDefault(False)
        done_btn.clicked.connect(self.done_clicked)
        cancel_btn = QPushButton("Cancel", objectName="secondary")
        cancel_btn.setAutoDefault(False)
        cancel_btn.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(cancel_btn)
        buttons.addWidget(done_btn)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(8)
        layout.addWidget(QLabel("Ignored trains", objectName="heading"))
        hint = QLabel(
            "Trains with any of these words in their name are left off the board.",
            objectName="detail",
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addLayout(self.word_rows)
        layout.addLayout(add_row)
        layout.addSpacing(8)
        layout.addLayout(buttons)
        self.show_words()

    def show_words(self):
        while self.word_rows.count():
            row = self.word_rows.takeAt(0).widget()
            row.deleteLater()
        for word, on in self.words.items():
            row = QWidget()
            check = QCheckBox(word, checked=on)
            check.toggled.connect(lambda on, word=word: self.words.update({word: on}))
            remove_btn = QToolButton(objectName="zoom", toolTip=f"Remove {word}")
            remove_btn.setIconSize(QSize(14, 14))
            set_icon(remove_btn, "remove", "−")
            remove_btn.clicked.connect(lambda _, word=word: self.remove_word(word))
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(check, 1)
            layout.addWidget(remove_btn)
            self.word_rows.addWidget(row)

    def add_word(self):
        word = self.new_word.text().strip().upper()
        if word:
            self.words[word] = True  # added to be ignored
            self.new_word.clear()
            self.show_words()

    def remove_word(self, word: str):
        self.words.pop(word, None)
        self.show_words()

    def done_clicked(self):
        if self.words != settings.IGNORED_TRAINS:
            self.engine.set_ignored(self.words)
        self.accept()
