"""OpenPdfPad 入口。"""

from __future__ import annotations

import ctypes
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from app.i18n import install_chinese_translator
from app.resources import app_icon_path
from app.theme import enable_dpi_awareness
from app.main_window import MainWindow


def main() -> int:
    enable_dpi_awareness()
    if sys.platform == "win32":
        # Windows 11 任务栏按 AppUserModelID 归属图标，避免回退到通用 Python 图标
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "OpenPdfPad.Editor.1"
            )
        except (AttributeError, OSError):
            pass
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    install_chinese_translator(app)
    app.setApplicationName("OpenPdfPad")
    app.setOrganizationName("OpenPdfPad")
    icon = QIcon(str(app_icon_path()))
    app.setWindowIcon(icon)

    window = MainWindow()
    window.setWindowIcon(icon)
    window.showMaximized()
    if len(sys.argv) > 1 and sys.argv[1].lower().endswith(".pdf"):
        window.open_file(sys.argv[1])
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
