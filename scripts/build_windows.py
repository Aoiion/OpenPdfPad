"""Windows 11 单文件打包脚本（需要 pyinstaller）。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("请先运行：python -m pip install -r requirements-dev.txt")
        return 1

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "OpenPdfPad",
        "--icon",
        str(ROOT / "assets" / "app_icon.ico"),
        "--add-data",
        f"{ROOT / 'assets' / 'app_icon.ico'};assets",
        # 只收集应用实际用到的 Qt 插件与 PyMuPDF 运行时，避免把
        # QML / WebEngine / onnxruntime 等无关依赖打进单文件（体积可降 2/3）
        "--collect-binaries",
        "pymupdf",
        "--collect-data",
        "pymupdf",
        str(ROOT / "main.py"),
    ]
    return subprocess.call(cmd, cwd=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
