import sys

from PySide6.QtGui import QIcon

# name -> (SF Symbol on macOS, Qt's theme icon on Windows and Linux)
ICONS = {
    "play": ("play.fill", QIcon.ThemeIcon.MediaPlaybackStart),
    "pause": ("pause.fill", QIcon.ThemeIcon.MediaPlaybackPause),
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
    "up": ("chevron.up", QIcon.ThemeIcon.GoUp),
    "down": ("chevron.down", QIcon.ThemeIcon.GoDown),
    "open": ("chevron.down", QIcon.ThemeIcon.GoDown),
    "closed": ("chevron.right", QIcon.ThemeIcon.GoNext),
    "info": ("info.circle", QIcon.ThemeIcon.DialogInformation),
    "zoom_in": ("plus.magnifyingglass", QIcon.ThemeIcon.ZoomIn),
    "zoom_out": ("minus.magnifyingglass", QIcon.ThemeIcon.ZoomOut),
    "fit_india": ("map", QIcon.ThemeIcon.ZoomFitBest),
}


def icon(name: str) -> QIcon:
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
