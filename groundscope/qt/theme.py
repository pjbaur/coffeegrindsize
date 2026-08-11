"""Groundscope Qt theme: palette + QSS loader."""

import logging
from importlib import resources

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

BG_APP = "#FAFAF7"
BG_CARD = "#FFFFFF"
BG_SIDEBAR = "#F5F2EE"
ACCENT = "#5C3A1E"
ACCENT_HOVER = "#74492A"
ACCENT_PRESSED = "#432912"
TEXT_PRIMARY = "#1F1A15"
TEXT_MUTED = "#6F665D"
BORDER = "#E5E0D8"
SUCCESS = "#3F7D3F"
WARNING = "#B57F1A"
DANGER = "#9E3B2C"
#: Categorical series palette for multi-session charts (compare overlay). Validated with the
#: dataviz palette validator on the white card surface: CVD-safe adjacent pairs, fixed slot
#: order, never cycled. Aqua/yellow sit below 3:1 contrast on white — any chart using them
#: must pair color with a legend + table (see the compare pane).
SERIES = ("#2A78D6", "#EB6834", "#1BAF7A", "#EDA100")

_QSS_PACKAGE = "groundscope.resources.styles"
_QSS_NAME = "groundscope.qss"


def load_qss() -> str:
    """Return the Groundscope stylesheet, or an empty string if it is missing.

    Reads through ``importlib.resources`` so the lookup behaves identically in a
    PyInstaller bundle and in a source checkout.

    Missing styling must never take a user's app down, so this degrades to an
    unstyled window and warns. ``packaging/smoke_bundle.sh`` greps for that
    warning, which turns a packaging slip into a loud build failure instead of a
    silently unstyled app.
    """
    try:
        return resources.files(_QSS_PACKAGE).joinpath(_QSS_NAME).read_text(encoding="utf-8")
    except (FileNotFoundError, ModuleNotFoundError, OSError):
        logging.getLogger(__name__).warning("Groundscope QSS not found (%s/%s)", _QSS_PACKAGE, _QSS_NAME)
        return ""


def apply(app: QApplication) -> None:
    app.setStyle("Fusion")

    font = QFont()
    font.setFamilies(["Inter", "SF Pro Text"])
    font.setPointSize(13)
    app.setFont(font)

    app.setStyleSheet(load_qss())
