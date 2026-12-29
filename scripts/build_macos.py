"""构建 OpenPdfPad macOS 应用包（.app 与 .dmg），并注册 PDF 打开方式。"""

from __future__ import annotations

import os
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


def qt_translations() -> list[Path]:
    """返回需要随包分发的 Qt 中文翻译文件。"""
    import PySide6

    folder = Path(PySide6.__file__).resolve().parent / "Qt" / "translations"
    return [folder / name for name in ("qtbase_zh_CN.qm", "qt_zh_CN.qm") if (folder / name).is_file()]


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


def codesign_command(bundle: Path, identity: str = "-") -> list[str]:
    """ad-hoc 签名不可带 --options runtime，否则系统拒绝加载包内 libpython dylib。"""
    cmd = ["codesign", "--force", "--deep", "--sign", identity]
    if identity != "-":
        cmd.extend(["--options", "runtime", "--timestamp"])
    return [*cmd, str(bundle)]


def stash_previous_outputs(extra: Path | None = None) -> None:
    """把上一次构建产物移到系统临时目录，避免覆盖时大批量删除旧文件。"""
    stale = [ROOT / "dist" / APP_NAME, APP_BUNDLE]
    if extra is not None:
        stale.append(extra)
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
    stash_previous_outputs(ROOT / "dist" / "dmg_stage")
    translation_args: list[str] = []
    for qm in qt_translations():
        translation_args.extend(["--add-data", f"{qm}:translations"])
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
        *translation_args,
        str(ROOT / "main.py"),
    ]
    rc = subprocess.call(cmd, cwd=ROOT)
    if rc != 0:
        return rc

    patch_info_plist(version)
    sign_identity = os.environ.get("OPPDF_MACOS_SIGN_IDENTITY", "-")
    if shutil.which("codesign"):
        subprocess.run(codesign_command(APP_BUNDLE, sign_identity), check=False, capture_output=True)
    if sign_identity != "-":
        notarize(APP_BUNDLE)
    register_launch_services()

    # DMG 内附中文安装说明，避免无 Apple Developer ID 的 ad-hoc 签名被 Gatekeeper 拦截时用户无从下手
    stage = ROOT / "dist" / "dmg_stage"
    stage.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ditto", str(APP_BUNDLE), str(stage / APP_BUNDLE.name)], check=True)
    (stage / "安装说明.txt").write_text(
        "OpenPdfPad macOS 安装说明\n\n"
        "1. 将 OpenPdfPad.app 拖入「应用程序」文件夹。\n"
        "2. 首次打开若提示「已损坏，无法打开」或「来自身份不明的开发者」，"
        "请打开「终端」执行下面命令后重新打开：\n\n"
        "   xattr -dr com.apple.quarantine /Applications/OpenPdfPad.app\n\n"
        "（本项目为开源免费软件，未购买 Apple Developer ID 证书时 macOS 会默认拦截临时签名应用。）\n",
        encoding="utf-8",
    )
    subprocess.run(
        [
            "hdiutil",
            "create",
            "-volname",
            APP_NAME,
            "-srcfolder",
            str(stage),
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


def notarize(bundle: Path) -> None:
    """配置了 Apple Developer 凭据时自动公证，使下载后可直接双击打开。"""
    apple_id = os.environ.get("OPPDF_APPLE_ID")
    team_id = os.environ.get("OPPDF_APPLE_TEAM_ID")
    app_password = os.environ.get("OPPDF_APPLE_APP_PASSWORD")
    if not (apple_id and team_id and app_password):
        return
    zip_path = ROOT / "dist" / "OpenPdfPad-notarize.zip"
    subprocess.run(
        ["ditto", "-c", "-k", "--keepParent", str(bundle), str(zip_path)], check=True
    )
    submit = subprocess.run(
        [
            "xcrun", "notarytool", "submit", str(zip_path),
            "--apple-id", apple_id, "--team-id", team_id, "--password", app_password,
            "--wait",
        ],
        check=False, capture_output=True, text=True,
    )
    if submit.returncode != 0:
        print("notarization failed:", submit.stderr[-1000:])
        return
    subprocess.run(["xcrun", "stapler", "staple", str(bundle)], check=False)


if __name__ == "__main__":
    raise SystemExit(main())
