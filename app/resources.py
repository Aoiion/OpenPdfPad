"""应用资源路径解析（兼容源码运行与 PyInstaller 单文件打包）。"""

from __future__ import annotations

import sys
from pathlib import Path


def asset_path(name: str) -> Path:
    if getattr(sys, "frozen", False):
        base = Path(sys._MEIPASS)  # type: ignore[attr-defined]
    else:
        base = Path(__file__).resolve().parent.parent
    return base / "assets" / name


def app_icon_path() -> Path:
    return asset_path("app_icon.ico")
