import asyncio

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

CAPTCHA_WIDTH = 320  # px, etrain.info's image is tiny, scaled up so it's readable
KEY_COLUMNS = 5  # etrain.info gives 15 keys, 3 rows of 5


async def ask_captcha(parent: QWidget, keys: list[str], error: str, file: str) -> str:
    # the fetch waits here for an answer while the window keeps running.
    # with keys one of them is picked, without them (after a few wrong keys)
    # the text in the image is typed
    answer = asyncio.get_running_loop().create_future()

    def pick(key: str):
        key = key.strip()
        if not key:
            return
        if not answer.done():
            answer.set_result(key)
        dialog.accept()

    def closed():
        if not answer.done():
            answer.set_exception(Exception("captcha closed without an answer"))

    dialog = QDialog(parent)
    dialog.setWindowTitle("Captcha")
    image = QLabel()
    image.setPixmap(
        QPixmap(file).scaledToWidth(
            CAPTCHA_WIDTH, Qt.TransformationMode.SmoothTransformation
        )
    )
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(18, 16, 18, 16)
    layout.setSpacing(10)
    if error and error != "None":  # etrainlib passes str(None) when there's none
        layout.addWidget(QLabel(error, objectName="captcha_error"))
    layout.addWidget(image)

    if keys:
        layout.addWidget(QLabel("Choose the key that matches:", objectName="detail"))
        grid = QGridLayout()
        grid.setSpacing(8)
        for i, key in enumerate(keys):
            btn = QPushButton(key, objectName="secondary")
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.clicked.connect(lambda _, key=key: pick(key))
            grid.addWidget(btn, i // KEY_COLUMNS, i % KEY_COLUMNS)
        layout.addLayout(grid)
    else:
        layout.addWidget(QLabel("Type the text in the image:", objectName="detail"))
        text = QLineEdit(objectName="search")
        submit = QPushButton("Submit", objectName="primary")
        text.returnPressed.connect(lambda: pick(text.text()))
        submit.clicked.connect(lambda: pick(text.text()))
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(text, 1)
        row.addWidget(submit)
        layout.addLayout(row)
        text.setFocus()
    dialog.rejected.connect(closed)

    dialog.open()  # a sheet on the dashboard, doesn't block the loop like exec()
    try:
        key = await answer
    finally:
        dialog.close()
        dialog.deleteLater()
    print(f"Captcha answer: {key}")
    return key
