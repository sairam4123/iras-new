from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QWidget

from .theme import current_theme

SPIN_MS = 33  # about 30 frames a second
SPIN_STEP = 12  # degrees a frame, about a turn a second
ARC = 270  # degrees of the circle drawn, the gap shows it turning


class Spinner(QWidget):
    # an arc going round, for what's still being made
    def __init__(self, size: int = 14):
        super().__init__()
        self.setFixedSize(size, size)
        self.angle = 0
        self.timer = QTimer(self, interval=SPIN_MS)
        self.timer.timeout.connect(self.step)

    def step(self):
        self.angle = (self.angle + SPIN_STEP) % 360
        self.update()

    def showEvent(self, event):
        self.timer.start()  # turns only while it can be seen
        super().showEvent(event)

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        width = max(1.5, self.width() / 8)
        rect = QRectF(self.rect()).adjusted(width, width, -width, -width)
        pen = QPen(QColor(current_theme()["accent"]), width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(pen)
        # Qt's angles are 1/16 degree, counter-clockwise, so minus turns it clockwise
        painter.drawArc(rect, -self.angle * 16, ARC * 16)


def spinner_cell(tip: str) -> QWidget:
    # centred in a table cell, which would stretch it to the whole cell
    box = QWidget(toolTip=tip)
    layout = QHBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(Spinner(), 0, Qt.AlignmentFlag.AlignCenter)
    return box
