"""OpenPdfPad 卸载程序（清理右键菜单、快捷方式与安装目录）。"""

from __future__ import annotations

import ctypes
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from win_install import (
    APP_NAME,
    APP_VERSION,
    default_install_dir,
    notify_shell,
    remove_shortcuts,
    remove_uninstall_entry,
    register_context_menu,
    resource_path,
    stop_running_app,
)

MB_YESNO = 0x00000004
MB_ICONQUESTION = 0x00000020
MB_ICONINFORMATION = 0x00000040
IDYES = 6


def message_box(text: str, title: str, flags: int) -> int:
    return ctypes.windll.user32.MessageBoxW(None, text, title, flags)


def installed_dir() -> Path:
    import winreg

    from win_install import UNINSTALL_KEY

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as key:
            loc = winreg.QueryValueEx(key, "InstallLocation")[0]
            if loc and Path(loc).exists():
                return Path(loc)
    except OSError:
        pass
    return default_install_dir()


def do_uninstall(target: Path) -> None:
    stop_running_app()
    register_context_menu(target, False)
    remove_shortcuts()
    remove_uninstall_entry()
    notify_shell()

    exe = Path(sys.executable).resolve()
    if exe.is_file() and target.resolve() in exe.parents:
        # 正在运行的 uninstall.exe 无法自删：复制到临时目录后再启动一个清理进程
        tmp = Path(tempfile.gettempdir()) / "openpdfpad_cleanup.exe"
        try:
            shutil.copyfile(exe, tmp)
            subprocess.Popen(
                [str(tmp), "/S", f"/CLEANUP={target}"],
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
                close_fds=True,
            )
            return
        except OSError:
            pass
    if target.exists():
        shutil.rmtree(target, ignore_errors=True)


def main() -> int:
    cleanup = None
    silent = False
    for arg in sys.argv[1:]:
        low = arg.lower()
        if low in ("/s", "/silent", "--silent"):
            silent = True
        elif low.startswith("/cleanup="):
            cleanup = Path(arg.split("=", 1)[1].strip('"'))

    if cleanup is not None:
        if cleanup.exists():
            shutil.rmtree(cleanup, ignore_errors=True)
        notify_shell()
        try:
            tmp = Path(sys.executable).resolve()
            cmd = f'cmd /c ping -n 2 127.0.0.1 >nul & del /f /q "{tmp}"'
            subprocess.Popen(cmd, shell=True, close_fds=True)
        except OSError:
            pass
        return 0

    target = installed_dir()
    if silent:
        do_uninstall(target)
        return 0

    title = f"卸载 {APP_NAME}"
    res = message_box(
        f"确定要卸载 {APP_NAME} {APP_VERSION} 吗？\n\n"
        "将同时移除 PDF 右键菜单、快捷方式和安装目录中的程序文件。",
        title,
        MB_YESNO | MB_ICONQUESTION,
    )
    if res == IDYES:
        do_uninstall(target)
        message_box(f"{APP_NAME} 已卸载。", title, MB_ICONINFORMATION)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
