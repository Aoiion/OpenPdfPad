"""构建 OpenPdfPad macOS 应用包（.app 与 .dmg），并注册 PDF 打开方式。"""

from __future__ import annotations

import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_NAME = "OpenPdfPad"
BUNDLE_ID = "com.openpdfpad.editor"
APP_BUNDLE = ROOT / "dist" / f"{APP_NAME}.app"
DMG_PATH = ROOT / "dist" / f"{APP_NAME}.dmg"
LSREGISTER = (
    "/System/Library/Frameworks/CoreServices.framework/Frameworks/"
    "LaunchServices.framework/Support/lsregister"
)


def app_version() -> str:
    text = (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    return match.group(1) if match else "0.0.0"


def ensure_icns() -> Path:
    icns = ROOT / "assets" / "app_icon.icns"
    if not icns.is_file():
        subprocess.run([sys.executable, str(ROOT / "scripts" / "make_icns.py")], check=True, cwd=ROOT)
    return icns


def patch_info_plist(version: str) -> None:
    plist_path = APP_BUNDLE / "Contents" / "Info.plist"
    with plist_path.open("rb") as f:
        info = plistlib.load(f)
    info["CFBundleName"] = APP_NAME
    info["CFBundleDisplayName"] = APP_NAME
    info["CFBundleIdentifier"] = BUNDLE_ID
    info["CFBundleShortVersionString"] = version
    info["CFBundleVersion"] = version
    info["CFBundleIconFile"] = "app_icon.icns"
    info["NSHighResolutionCapable"] = True
    info["LSMinimumSystemVersion"] = "11.0"
    info["NSPrincipalClass"] = "NSApplication"
    info["CFBundleDocumentTypes"] = [
        {
            "CFBundleTypeName": "PDF Document",
            "CFBundleTypeRole": "Editor",
            "CFBundleTypeExtensions": ["pdf"],
            "CFBundleTypeMIMETypes": ["application/pdf"],
            "LSItemContentTypes": ["com.adobe.pdf"],
            "CFBundleIconFile": "app_icon.icns",
        }
    ]
    with plist_path.open("wb") as f:
        plistlib.dump(info, f)
    subprocess.run(["plutil", "-lint", str(plist_path)], check=True)


def stash_previous_outputs() -> None:
    """把上一次构建产物移到系统临时目录，避免覆盖时大批量删除旧文件。"""
    stale = [ROOT / "dist" / APP_NAME, APP_BUNDLE]
    if not any(path.exists() for path in stale):
        return
    stash = Path(tempfile.mkdtemp(prefix="openpdfpad_prev_"))
    for path in stale:
        if path.exists():
            shutil.move(str(path), str(stash / path.name))
    print("stashed previous build:", stash)


def register_launch_services() -> None:
    """让 Finder 的「打开方式」立即识别本应用（失败不阻断构建）。"""
    if Path(LSREGISTER).is_file():
        subprocess.run([LSREGISTER, "-f", str(APP_BUNDLE)], check=False)


def main() -> int:
    if sys.platform != "darwin":
        print("错误：此脚本仅用于 macOS")
        return 1
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("请先运行：python -m pip install -r requirements-dev.txt")
        return 1

    icns = ensure_icns()
    version = app_version()
    stash_previous_outputs()
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--onedir",
        "--windowed",
        "--name",
        APP_NAME,
        "--osx-bundle-identifier",
        BUNDLE_ID,
        "--icon",
        str(icns),
        "--add-data",
        f"{icns}:assets",
        "--add-data",
        f"{ROOT / 'assets' / 'app_icon.png'}:assets",
        "--collect-binaries",
        "pymupdf",
        "--collect-data",
        "pymupdf",
        str(ROOT / "main.py"),
    ]
    rc = subprocess.call(cmd, cwd=ROOT)
    if rc != 0:
        return rc

    patch_info_plist(version)
    if shutil.which("codesign"):
        subprocess.run(
            ["codesign", "--force", "--deep", "--sign", "-", str(APP_BUNDLE)],
            check=False,
            capture_output=True,
        )
    register_launch_services()

    subprocess.run(
        [
            "hdiutil",
            "create",
            "-volname",
            APP_NAME,
            "-srcfolder",
            str(APP_BUNDLE),
            "-ov",
            "-format",
            "UDZO",
            str(DMG_PATH),
        ],
        check=True,
    )
    print("built:", APP_BUNDLE)
    print("built:", DMG_PATH)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
