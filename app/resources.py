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
    """按平台选择原生图标格式（macOS: icns，Windows: ico），并回退到 PNG。"""
    preferred = "app_icon.icns" if sys.platform == "darwin" else "app_icon.ico"
    path = asset_path(preferred)
    return path if path.is_file() else asset_path("app_icon.png")
