"""Qt 中文翻译加载：让打开/保存对话框与标准按钮在 macOS/Windows 均显示中文。"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QTranslator
from PySide6.QtWidgets import QApplication


def _translation_dirs() -> list[Path]:
    dirs: list[Path] = []
    if getattr(sys, "frozen", False):
        base = Path(sys._MEIPASS)  # type: ignore[attr-defined]
        dirs.extend([base / "translations", base / "PySide6" / "Qt" / "translations"])
    else:
        try:
            import PySide6

            dirs.append(Path(PySide6.__file__).resolve().parent / "Qt" / "translations")
        except ImportError:
            pass
    return dirs


def install_chinese_translator(app: QApplication | None = None) -> None:
    """加载 qtbase_zh_CN.qm / qt_zh_CN.qm，保持 translator 实例存活。"""
    app = app or QApplication.instance()
    if app is None:
        return
    keep: list[QTranslator] = getattr(app, "_oppdf_translators", [])
    if keep:
        return
    dirs = _translation_dirs()
    for name in ("qtbase_zh_CN.qm", "qt_zh_CN.qm"):
        for folder in dirs:
            path = folder / name
            if not path.is_file():
                continue
            translator = QTranslator(app)
            if translator.load(str(path)):
                app.installTranslator(translator)
                keep.append(translator)
            break
    app._oppdf_translators = keep  # type: ignore[attr-defined]
