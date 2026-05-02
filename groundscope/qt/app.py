"""Groundscope Qt application entrypoint."""

import sys

from PySide6.QtWidgets import QApplication

from groundscope.qt.main_window import MainWindow
from groundscope.qt.theme import apply as apply_theme


def main(argv: list[str] | None = None) -> int:
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("Groundscope")
    app.setOrganizationName("Groundscope")
    apply_theme(app)
    window = MainWindow()
    window.show()
    return app.exec()
