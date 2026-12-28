"""构建 OpenPdfPad Windows 安装程序（单文件向导 + 卸载程序）。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "installer_build"
ICON = ROOT / "assets" / "app_icon.ico"


def run_pyinstaller(args: list[str]) -> int:
    # 不使用 --clean：独立 workpath + --noconfirm 已足够，避免触发批量删除保护
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", *args]
    return subprocess.call(cmd, cwd=ROOT)


def main() -> int:
    main_exe = ROOT / "dist" / "OpenPdfPad.exe"
    if not main_exe.exists():
        print("请先运行 python scripts/build_windows.py 生成 dist/OpenPdfPad.exe")
        return 1

    BUILD.mkdir(exist_ok=True)
    # 1) 构建轻量卸载程序
    rc = run_pyinstaller(
        [
            "--onefile",
            "--windowed",
            "--name", "uninstall",
            "--icon", str(ICON),
            "--add-data", f"{ICON};.",
            "--distpath", str(BUILD),
            "--workpath", str(BUILD / "work_uninstall"),
            "--specpath", str(BUILD / "spec_uninstall"),
            str(ROOT / "installer" / "uninstall.py"),
        ]
    )
    if rc:
        return rc
    uninstall_exe = BUILD / "uninstall.exe"
    if not uninstall_exe.exists():
        print("卸载程序构建失败")
        return 1

    # 2) 构建可选的系统右键菜单管理员注册助手
    rc = run_pyinstaller(
        [
            "--onefile",
            "--windowed",
            "--name", "admin_register",
            "--icon", str(ICON),
            "--distpath", str(BUILD),
            "--workpath", str(BUILD / "work_admin"),
            "--specpath", str(BUILD / "spec_admin"),
            str(ROOT / "installer" / "admin_register.py"),
        ]
    )
    if rc:
        return rc
    admin_exe = BUILD / "admin_register.exe"
    if not admin_exe.exists():
        print("管理员注册助手构建失败")
        return 1

    # 3) 构建安装向导，内嵌主程序、卸载程序与管理员注册助手
    rc = run_pyinstaller(
        [
            "--onefile",
            "--windowed",
            "--name", "OpenPdfPad-Setup",
            "--icon", str(ICON),
            "--add-data", f"{main_exe};.",
            "--add-data", f"{uninstall_exe};.",
            "--add-data", f"{admin_exe};.",
            "--add-data", f"{ICON};.",
            "--distpath", str(ROOT / "dist"),
            "--workpath", str(BUILD / "work_setup"),
            "--specpath", str(BUILD / "spec_setup"),
            str(ROOT / "installer" / "setup.py"),
        ]
    )
    if rc:
        return rc
    setup_exe = ROOT / "dist" / "OpenPdfPad-Setup.exe"
    if not setup_exe.exists():
        print("安装程序构建失败")
        return 1
    print(f"OK: {setup_exe} ({setup_exe.stat().st_size / 1024 / 1024:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
