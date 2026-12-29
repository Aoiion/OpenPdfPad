"""Windows 11 单文件打包脚本（需要 pyinstaller）。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def qt_translations() -> list[Path]:
    import PySide6

    folder = Path(PySide6.__file__).resolve().parent / "Qt" / "translations"
    return [folder / name for name in ("qtbase_zh_CN.qm", "qt_zh_CN.qm") if (folder / name).is_file()]

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("请先运行：python -m pip install -r requirements-dev.txt")
        return 1

    translation_args: list[str] = []
    for qm in qt_translations():
        translation_args.extend(["--add-data", f"{qm};translations"])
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
        *translation_args,
        str(ROOT / "main.py"),
    ]
    return subprocess.call(cmd, cwd=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
