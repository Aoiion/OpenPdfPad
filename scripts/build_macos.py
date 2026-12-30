"""构建 OpenPdfPad macOS 安装包（.app / .pkg / .dmg），并注册 PDF 打开方式。"""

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
PKG_PATH = ROOT / "dist" / f"{APP_NAME}.pkg"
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
    stale = [ROOT / "dist" / APP_NAME, APP_BUNDLE, PKG_PATH, DMG_PATH]
    if extra is not None:
        stale.append(extra)
    if not any(path.exists() for path in stale):
        return
    stash = Path(tempfile.mkdtemp(prefix="openpdfpad_prev_"))
    for path in stale:
        if path.exists():
            shutil.move(str(path), str(stash / path.name))
    print("stashed previous build:", stash)


def unregister_non_app_bundles() -> None:
    """注销构建目录/临时目录/挂载 DMG 中的同 bundle ID 应用。

    macOS Installer 的 bundle relocation 会扫描 LaunchServices：只要别处注册了同
    CFBundleIdentifier 的 .app，就会把 pkg 的安装目标重定向过去，导致
    /Applications 里看不到应用。构建脚本绝不能注册 dist/ 下的副本，并在构建结束
    清理所有非 /Applications 的旧注册。
    """
    if not Path(LSREGISTER).is_file():
        return
    dump = subprocess.run([LSREGISTER, "-dump"], capture_output=True, text=True, check=False).stdout
    for path in sorted(set(re.findall(r"path:\s+(.+?)\s+\(0x[0-9a-fA-F]+\)", dump))):
        if path.endswith(f"{APP_NAME}.app") and not path.startswith("/Applications/"):
            subprocess.run([LSREGISTER, "-u", path], check=False, capture_output=True)


def register_installed_app() -> None:
    """只注册 /Applications 中的正式安装副本，让 Finder「打开方式」立即识别。"""
    installed = Path("/Applications") / f"{APP_NAME}.app"
    if Path(LSREGISTER).is_file() and installed.is_dir():
        subprocess.run([LSREGISTER, "-f", str(installed)], check=False, capture_output=True)


POSTINSTALL_SCRIPT = """#!/bin/sh
set -u
TARGET="/Applications/OpenPdfPad.app"
LSREG="/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"
if [ ! -d "$TARGET/Contents" ]; then
  CANDIDATE=$("$LSREG" -dump 2>/dev/null | awk '/^[[:space:]]*path:/ {print $2}' \\
    | grep '/OpenPdfPad\\.app$' | grep -v '^/Volumes/' | grep -v "^$TARGET$" | head -n 1)
  if [ -n "$CANDIDATE" ] && [ -d "$CANDIDATE/Contents" ]; then
    ditto "$CANDIDATE" "$TARGET" || true
  fi
fi
if [ -d "$TARGET/Contents" ]; then
  "$LSREG" -f "$TARGET" >/dev/null 2>&1 || true
fi
exit 0
"""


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
    unregister_non_app_bundles()
    register_installed_app()

    pkg = build_pkg(version, sign_identity)
    dmg = build_dmg(pkg)
    unregister_non_app_bundles()
    print("built:", APP_BUNDLE)
    print("built:", pkg)
    print("built:", dmg)
    return 0


def prepare_pkg_root(root: Path, bundle: Path = APP_BUNDLE) -> Path:
    """准备 pkg 的 payload 根目录：必须保留 .app 后缀才能被系统识别为应用。"""
    root.mkdir(parents=True, exist_ok=True)
    target = root / bundle.name
    if sys.platform == "darwin":
        subprocess.run(["ditto", str(bundle), str(target)], check=True)
    else:
        shutil.copytree(bundle, target, dirs_exist_ok=True)
    return target


def build_pkg(version: str, sign_identity: str) -> Path:
    """生成双击即装的 .pkg：自动安装到 /Applications/OpenPdfPad.app，无需任何拖拽。"""
    with tempfile.TemporaryDirectory(prefix="oppdf_pkg_") as tmp:
        work = Path(tmp)
        root = work / "root"
        prepare_pkg_root(root, APP_BUNDLE)
        scripts_dir = work / "scripts"
        scripts_dir.mkdir()
        postinstall = scripts_dir / "postinstall"
        postinstall.write_text(POSTINSTALL_SCRIPT, encoding="utf-8")
        postinstall.chmod(0o755)
        component = work / "component.pkg"
        cmd = [
            "pkgbuild",
            "--root", str(root),
            "--identifier", BUNDLE_ID,
            "--version", version,
            "--install-location", "/Applications",
            "--ownership", "recommended",
            "--scripts", str(scripts_dir),
        ]
        if sign_identity != "-":
            cmd.extend(["--sign", sign_identity])
        cmd.append(str(component))
        subprocess.run(cmd, check=True)

        resources = work / "resources"
        resources.mkdir()
        (resources / "welcome.html").write_text(
            "<html><head><meta charset='utf-8'><title>OpenPdfPad</title></head>"
            "<body style='font-family:-apple-system,sans-serif;font-size:14px;line-height:1.7'>"
            "<h2>欢迎安装 OpenPdfPad</h2>"
            "<p>开源、无授权弹窗的轻量 PDF 编辑器，支持 Windows 11 与 macOS。</p>"
            "<p>点击「继续」「安装」，应用会自动安装到「应用程序」，并关联 PDF 打开方式。</p>"
            "<p>若双击 pkg 时提示「无法打开，因为无法验证开发者」，请按住 Control 键点按 pkg，"
            "选择「打开」→「仍要打开」。</p>"
            "<p>若首次运行应用时提示「来自身份不明的开发者」，请打开「终端」执行：</p>"
            "<pre style='background:#f5f5f5;padding:10px;border-radius:6px'>"
            "xattr -dr com.apple.quarantine /Applications/OpenPdfPad.app</pre>"
            "</body></html>",
            encoding="utf-8",
        )
        distribution = work / "distribution.xml"
        distribution.write_text(
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<installer-gui-script minSpecVersion="1">\n'
            f"    <title>{APP_NAME}</title>\n"
            '    <welcome file="welcome.html" mime-type="text/html"/>\n'
            '    <options customize="never" require-scripts="false"/>\n'
            "    <choices-outline>\n"
            '        <line choice="default"/>\n'
            f'        <line choice="{BUNDLE_ID}"/>\n'
            "    </choices-outline>\n"
            '    <choice id="default"/>\n'
            f'    <choice id="{BUNDLE_ID}" visible="false">\n'
            f'        <pkg-ref id="{BUNDLE_ID}"/>\n'
            "    </choice>\n"
            f'    <pkg-ref id="{BUNDLE_ID}" version="{version}">component.pkg</pkg-ref>\n'
            "</installer-gui-script>\n",
            encoding="utf-8",
        )
        pkg_cmd = [
            "productbuild",
            "--distribution", str(distribution),
            "--package-path", str(work),
            "--resources", str(resources),
        ]
        if sign_identity != "-":
            pkg_cmd.extend(["--sign", sign_identity])
        pkg_cmd.append(str(PKG_PATH))
        subprocess.run(pkg_cmd, check=True)
    return PKG_PATH


def prepare_dmg_stage(stage: Path, pkg: Path, bundle: Path = APP_BUNDLE) -> Path:
    """准备 DMG 内容：.app、.pkg、Applications 快捷方式与中文安装说明。"""
    stage.mkdir(parents=True, exist_ok=True)
    target_bundle = stage / bundle.name
    if sys.platform == "darwin":
        subprocess.run(["ditto", str(bundle), str(target_bundle)], check=True)
    else:
        shutil.copytree(bundle, target_bundle, dirs_exist_ok=True)
    shutil.copy2(pkg, stage / pkg.name)
    apps_link = stage / "Applications"
    if apps_link.is_symlink() or apps_link.exists():
        apps_link.unlink()
    os.symlink("/Applications", apps_link)
    (stage / "安装说明.txt").write_text(
        "OpenPdfPad macOS 安装说明\n\n"
        "方式一（推荐，免拖拽）：\n"
        "  双击 OpenPdfPad.pkg，按提示点击「继续」「安装」，即可自动安装到「应用程序」。\n"
        "  若提示「无法验证开发者」，按住 Control 键点按 pkg →「打开」→「仍要打开」。\n\n"
        "方式二（拖拽安装）：\n"
        "  把 OpenPdfPad.app 拖到本窗口中的「Applications」图标上。\n\n"
        "首次打开若提示「已损坏，无法打开」或「来自身份不明的开发者」，"
        "请打开「终端」执行下面命令后重新打开：\n\n"
        "   xattr -dr com.apple.quarantine /Applications/OpenPdfPad.app\n\n"
        "（本项目为开源免费软件，未购买 Apple Developer ID 证书时 macOS 会默认拦截临时签名应用。）\n",
        encoding="utf-8",
    )
    return stage


def build_dmg(pkg: Path) -> Path:
    """生成包含 Applications 快捷方式、.pkg 与 .app 的 DMG，支持双击或拖拽安装。"""
    stage = prepare_dmg_stage(ROOT / "dist" / "dmg_stage", pkg)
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
    return DMG_PATH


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
