"""Application entry point shared by main.py and the installed console script."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from core import __version__
from core.config import load_config
from ui.main_window import MainWindow
from ui.styles import apply_app_style

APP_NAME = "proton-prefix-manager"
APP_DISPLAY_NAME = "Proton Prefix Manager"


def main() -> int:
    QApplication.setApplicationName(APP_NAME)
    QApplication.setApplicationDisplayName(APP_DISPLAY_NAME)
    QApplication.setApplicationVersion(__version__)
    # Lets Wayland compositors and task managers match the window to a
    # desktop entry of the same name when one is installed.
    QApplication.setDesktopFileName(APP_NAME)
    app = QApplication(sys.argv)
    apply_app_style(app, load_config())
    window = MainWindow()
    window.show()
    return app.exec()
