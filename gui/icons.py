import sys

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap

from iras import ROOT

# drawn ones, the same on every system: Material Symbols, Apache 2.0, see
# assets/icons/LICENSE
ICON_FILES = {
    "train": ROOT / "assets" / "icons" / "train.svg",
}

# name -> (SF Symbol on macOS, Qt's theme icon on Windows and Linux)
ICONS = {
    "play": ("play.fill", QIcon.ThemeIcon.MediaPlaybackStart),
    "pause": ("pause.fill", QIcon.ThemeIcon.MediaPlaybackPause),
    "stop": ("stop.fill", QIcon.ThemeIcon.MediaPlaybackStop),
    "skip": ("forward.end.fill", QIcon.ThemeIcon.MediaSkipForward),
    "fetch": ("arrow.clockwise", QIcon.ThemeIcon.ViewRefresh),
    "settings": ("gearshape", QIcon.ThemeIcon.DocumentProperties),
    "queue": ("sidebar.right", QIcon.ThemeIcon.GoNext),
    "clear": ("trash", QIcon.ThemeIcon.EditDelete),
    "volume": ("speaker.wave.2.fill", QIcon.ThemeIcon.AudioVolumeHigh),
    "muted": ("speaker.slash.fill", QIcon.ThemeIcon.AudioVolumeMuted),
    "station": ("mappin.and.ellipse", QIcon.ThemeIcon.GoHome),
    "add": ("plus", QIcon.ThemeIcon.ListAdd),
    "remove": ("minus", QIcon.ThemeIcon.ListRemove),
    "back": ("chevron.left", QIcon.ThemeIcon.GoPrevious),
    "return": ("arrow.uturn.backward", QIcon.ThemeIcon.GoPrevious),
    "up": ("chevron.up", QIcon.ThemeIcon.GoUp),
    "down": ("chevron.down", QIcon.ThemeIcon.GoDown),
    "open": ("chevron.down", QIcon.ThemeIcon.GoDown),
    "closed": ("chevron.right", QIcon.ThemeIcon.GoNext),
    "info": ("info.circle", QIcon.ThemeIcon.DialogInformation),
    "zoom_in": ("plus.magnifyingglass", QIcon.ThemeIcon.ZoomIn),
    "zoom_out": ("minus.magnifyingglass", QIcon.ThemeIcon.ZoomOut),
    "fit_india": ("map", QIcon.ThemeIcon.ZoomFitBest),
    "close": ("xmark", QIcon.ThemeIcon.WindowClose),
}


def icon(name: str) -> QIcon:
    if name in ICON_FILES:
        return QIcon(str(ICON_FILES[name]))
    sf_symbol, theme_icon = ICONS[name]
    if sys.platform == "darwin":
        return QIcon.fromTheme(sf_symbol)
    return QIcon.fromTheme(theme_icon)


def set_icon(btn, name: str, text: str):
    # the text stays as the label where this system has no icon for it
    found = icon(name)
    if found.isNull():
        btn.setText(text)
    else:
        btn.setIcon(found)


def tinted(name: str, colour: str, size: int, ratio: float) -> QPixmap:
    # the icon's shape in one colour, the files are drawn black. ratio is the
    # screen's device pixel ratio, so it's sharp on a Retina screen
    pixmap = icon(name).pixmap(QSize(size, size), ratio)
    painter = QPainter(pixmap)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(pixmap.rect(), QColor(colour))
    painter.end()
    return pixmap
