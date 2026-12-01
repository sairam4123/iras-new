import tomllib

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QGuiApplication, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenuBar,
    QVBoxLayout,
    QWidget,
)

from iras import ROOT

ICON_FILE = ROOT / "assets" / "icon.png"
ICON_SIZE = 96  # px
BRAND_ICON_SIZE = 24  # px, next to "IRAS" in the top bars
CARD_ICON_SIZE = 28  # px, on the map's brand card
ABOUT_WIDTH = 380  # px, long lines wrap instead of widening the window
COPYRIGHT = "© 2024-present sairam4123"
# (what, where it came from), the map's data
DATA_SOURCES = [
    ("Station locations", "Wikidata (CC0), datameet (ODbL)"),
    ("Rail lines", "datameet, etrain.info"),
    ("Boundaries", "datameet (CC0, CC BY 4.0)"),
]


def app_version() -> str:
    # pyproject.toml is only there when run from source
    try:
        with open(ROOT / "pyproject.toml", "rb") as fp:
            return tomllib.load(fp)["project"]["version"]
    except Exception:
        return ""


def wrapped(text: str, name: str) -> QLabel:
    label = QLabel(text, objectName=name, wordWrap=True)
    label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
    return label


def logo(size: int) -> QLabel:
    # drawn at the screen's own pixels, so it stays sharp on a Retina screen
    ratio = QGuiApplication.instance().devicePixelRatio()
    pixmap = QPixmap(str(ICON_FILE)).scaledToWidth(
        round(size * ratio), Qt.TransformationMode.SmoothTransformation
    )
    pixmap.setDevicePixelRatio(ratio)
    label = QLabel()
    label.setPixmap(pixmap)
    label.setFixedSize(size, size)
    return label


def brand_mark() -> QWidget:
    # the logo and the name, first in the dashboard's and the settings' top bar
    box = QWidget()
    layout = QHBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)
    layout.addWidget(logo(BRAND_ICON_SIZE))
    layout.addWidget(QLabel("IRAS", objectName="brand"))
    return box


class BrandCard(QFrame):
    # bottom right of the map, the name and the copyright, a click opens About
    def __init__(self, parent: QWidget):
        super().__init__(parent, objectName="card", toolTip="About IRAS")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        text = QVBoxLayout()
        text.setSpacing(0)
        text.addWidget(QLabel("IRAS", objectName="brand"))
        text.addWidget(QLabel(COPYRIGHT, objectName="brand_note"))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 6, 12, 6)
        layout.setSpacing(6)
        layout.addWidget(logo(CARD_ICON_SIZE))
        layout.addLayout(text)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            show_about(self.window())
        super().mouseReleaseEvent(event)


def show_about(parent: QWidget):
    dialog = QDialog(parent)
    dialog.setWindowTitle("About IRAS")
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.setFixedWidth(ABOUT_WIDTH)

    logo = QLabel(alignment=Qt.AlignmentFlag.AlignHCenter)
    logo.setPixmap(
        QPixmap(str(ICON_FILE)).scaledToWidth(
            ICON_SIZE, Qt.TransformationMode.SmoothTransformation
        )
    )
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(24, 20, 24, 20)
    layout.setSpacing(4)
    layout.addWidget(logo)
    layout.addSpacing(6)
    layout.addWidget(wrapped("IRAS", "title"))
    layout.addWidget(wrapped("Intelligent Railways Announcement System", "detail"))
    version = app_version()
    if version:
        layout.addWidget(wrapped(f"Version {version}", "detail"))
    layout.addSpacing(10)
    layout.addWidget(wrapped("Released under the Sairam Free License (SFL)", "detail"))
    layout.addWidget(wrapped(f"{COPYRIGHT} (Sairam Mangeshkar)", "detail"))

    layout.addSpacing(16)
    layout.addWidget(wrapped("Data sources", "heading"))
    for what, source in DATA_SOURCES:
        layout.addWidget(wrapped(f"{what}: {source}", "detail"))
    dialog.show()


def add_menu_bar(window: QWidget) -> QMenuBar:
    # macOS shows it at the top of the screen and moves About into the IRAS
    # menu, Windows and Linux show it at the top of the window
    bar = QMenuBar(window)
    help_menu = bar.addMenu("Help")
    about = QAction("About IRAS", bar, menuRole=QAction.MenuRole.AboutRole)
    about.triggered.connect(lambda: show_about(window))
    help_menu.addAction(about)
    return bar
