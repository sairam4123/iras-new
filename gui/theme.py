from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QPalette

# neutral greys, the one colour on screen is the macOS accent colour (see current_theme),
# besides red and green for late and early times in a train's details
THEMES = {
    "light": {
        "sea": "#E4E4E7",
        "land": "#FAFAF9",
        "border": "#D6D6DA",
        "rail": "#8E8E93",
        "tiers": ["#1C1C1E", "#636366", "#AEAEB2"],
        "text": "#1C1C1E",
        "muted": "#6E6E73",
        "card": "#FFFFFF",
        "card_border": "#D6D6DA",
        "field": "#F2F2F4",
        "late": "#D70015",  # system red and green, a train's times in its details
        "early": "#248A3D",
    },
    "dark": {
        "sea": "#141416",
        "land": "#222224",
        "border": "#3A3A3D",
        "rail": "#76767C",
        "tiers": ["#F2F2F7", "#AEAEB2", "#6E6E73"],
        "text": "#F2F2F7",
        "muted": "#A1A1A6",
        "card": "#2C2C2E",
        "card_border": "#3A3A3D",
        "field": "#1C1C1E",
        "late": "#FF6961",
        "early": "#30D158",
    },
}


def current_theme() -> dict:
    dark = QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    theme = dict(THEMES["dark" if dark else "light"])
    accent = QGuiApplication.palette().color(QPalette.ColorRole.Accent)
    theme["accent"] = accent.name()
    theme["accent_text"] = "#FFFFFF" if accent.lightnessF() < 0.6 else "#000000"
    theme["highlight"] = f"rgba({accent.red()}, {accent.green()}, {accent.blue()}, 56)"
    return theme


def theme_stylesheet(t: dict) -> str:
    # one stylesheet for the whole app, the picker and the dashboard share it
    return f"""
    QFrame#card, QFrame#controls {{
        background: {t["card"]}; border: 1px solid {t["card_border"]};
        border-radius: 10px;
    }}
    QLineEdit#search {{
        background: {t["field"]}; color: {t["text"]};
        border: 1px solid {t["card_border"]}; border-radius: 7px;
        padding: 7px 10px; font-size: 14px;
    }}
    QLineEdit#search:focus {{ border: 1px solid {t["accent"]}; }}
    QListWidget#results {{
        background: transparent; color: {t["text"]}; border: none; outline: none;
        font-size: 13px;
    }}
    QListWidget#results::item {{ padding: 5px 8px; border-radius: 6px; }}
    QListWidget#results::item:selected {{
        background: {t["highlight"]}; color: {t["text"]};
    }}
    QLabel#title {{ color: {t["text"]}; font-size: 18px; font-weight: 600; }}
    QLabel#brand {{ color: {t["text"]}; font-size: 17px; font-weight: 800; }}
    QLabel#brand_note {{ color: {t["muted"]}; font-size: 11px; }}
    QLabel#detail {{ color: {t["muted"]}; font-size: 13px; }}
    QPushButton#primary {{
        background: {t["accent"]}; color: {t["accent_text"]}; border: none;
        border-radius: 7px; padding: 7px 14px; font-weight: 600;
    }}
    QPushButton#secondary {{
        background: transparent; color: {t["text"]};
        border: 1px solid {t["card_border"]}; border-radius: 7px; padding: 7px 14px;
    }}
    QPushButton#secondary:hover {{ background: {t["highlight"]}; }}
    QPushButton#secondary:disabled {{ color: {t["muted"]}; background: transparent; }}
    QToolButton#zoom {{
        background: transparent; color: {t["text"]}; border: none; border-radius: 8px;
        font-size: 17px; min-width: 34px; min-height: 34px;
    }}
    QToolButton#zoom:hover {{ background: {t["highlight"]}; }}
    QToolTip {{
        background: {t["card"]}; color: {t["text"]};
        border: 1px solid {t["card_border"]}; padding: 4px 6px;
    }}

    QWidget#dashboard {{ background: {t["sea"]}; }}
    QSplitter::handle {{ background: transparent; }}
    QLabel#heading {{ color: {t["text"]}; font-size: 14px; font-weight: 600; }}
    QLabel#playing {{ color: {t["text"]}; font-size: 15px; font-weight: 600; }}
    QLabel#state {{
        color: {t["muted"]}; font-size: 12px; font-weight: 700; min-width: 64px;
    }}
    QLabel#state[state="playing"] {{ color: {t["accent"]}; }}
    QLabel#state[state="paused"] {{ color: {t["text"]}; }}
    QProgressBar#progress {{
        background: {t["field"]}; border: none; border-radius: 3px;
        max-height: 6px; min-height: 6px;
    }}
    QProgressBar#progress::chunk {{ background: {t["accent"]}; border-radius: 3px; }}
    QTableWidget#table {{
        background: transparent; color: {t["text"]}; border: none; outline: none;
        font-size: 13px; selection-background-color: {t["highlight"]};
        selection-color: {t["text"]};
    }}
    QHeaderView {{ background: transparent; border: none; }}
    QTableWidget#table::item {{ padding: 4px 6px; border: none; }}
    QTableWidget#table::item:selected {{
        background: {t["highlight"]}; color: {t["text"]};
    }}
    QHeaderView::section {{
        background: transparent; color: {t["muted"]}; border: none;
        border-bottom: 1px solid {t["card_border"]}; padding: 4px 6px;
        font-size: 12px; font-weight: 600;
    }}
    QToolButton#toggle {{
        background: transparent; color: {t["text"]}; border: none;
        font-size: 14px; font-weight: 600; padding: 0;
    }}
    QPlainTextEdit#log {{
        background: {t["field"]}; color: {t["text"]}; border: none;
        border-radius: 7px; padding: 4px; font-family: Menlo; font-size: 12px;
    }}
    QLabel#captcha_error {{ color: {t["text"]}; font-size: 13px; font-weight: 600; }}
    QPushButton#secondary:checked {{ background: {t["highlight"]}; }}
    QToolButton#play {{
        background: transparent; border: none; border-radius: 6px; padding: 2px;
    }}
    QToolButton#play:hover {{ background: {t["highlight"]}; }}
    QCheckBox {{ color: {t["text"]}; font-size: 13px; }}
    """
