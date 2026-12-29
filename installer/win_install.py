"""Windows 安装/卸载所需的注册表与快捷方式操作（仅当前用户，无需管理员权限）。"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from pathlib import Path

APP_NAME = "OpenPdfPad"
APP_VERSION = "0.5.1"
UNINSTALL_KEY = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP_NAME}"
CONTEXT_KEY = r"Software\Classes\SystemFileAssociations\.pdf\shell\OpenPdfPad"
SYSTEM_CONTEXT_KEY = r"SOFTWARE\Classes\SystemFileAssociations\.pdf\shell\OpenPdfPad"
DEFAULT_INSTALL_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Programs" / APP_NAME

SHCNE_ASSOCCHANGED = 0x08000000
SHCNF_IDLIST = 0x0000


def _reg_open(create: bool = True):
    import winreg

    if create:
        return winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY, 0, winreg.KEY_ALL_ACCESS)
    return winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY, 0, winreg.KEY_READ)


def _set_value(key, name: str, value: str) -> None:
    import winreg

    winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)


def default_install_dir() -> Path:
    return DEFAULT_INSTALL_DIR


def real_desktop_dir() -> Path:
    """Return the actual visible Desktop, respecting OneDrive / known-folder redirection."""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        # CSIDL_DESKTOPDIRECTORY = 0x0010, SHGFP_TYPE_CURRENT = 0
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buf) == 0 and buf.value:
            return Path(buf.value)
    except (AttributeError, OSError):
        pass
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
        ) as key:
            raw, _ = winreg.QueryValueEx(key, "Desktop")
            expanded = os.path.expandvars(raw)
            if expanded and Path(expanded).exists():
                return Path(expanded)
    except (OSError, TypeError):
        pass
    return Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop"


def install_shortcuts(target: Path, desktop: bool, start_menu: bool) -> None:
    exe = target / "OpenPdfPad.exe"
    icon = str(exe) + ",0"
    folders = []
    if desktop:
        folders.append(real_desktop_dir())
    if start_menu:
        folders.append(Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    for folder in folders:
        if not folder.exists():
            continue
        lnk = folder / f"{APP_NAME}.lnk"
        ps = (
            "$w=New-Object -ComObject WScript.Shell;"
            f"$s=$w.CreateShortcut('{lnk}');"
            f"$s.TargetPath='{exe}';"
            f"$s.WorkingDirectory='{target}';"
            f"$s.IconLocation='{icon}';"
            f"$s.Description='开源轻量 PDF 编辑器';"
            "$s.Save()"
        )
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            check=False,
            capture_output=True,
        )


def remove_shortcuts() -> None:
    paths = [
        real_desktop_dir() / f"{APP_NAME}.lnk",
        Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / f"{APP_NAME}.lnk",
    ]
    for p in paths:
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass


APP_REG_KEY = r"Software\Classes\Applications\OpenPdfPad.exe"
OPEN_WITH_LIST_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.pdf\OpenWithList"
OPEN_WITH_PROGIDS_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.pdf\OpenWithProgids"
PROGID_KEY = r"Software\Classes\OpenPdfPad.pdf"


def _delete_tree(root, key_path: str) -> None:
    import winreg

    try:
        with winreg.OpenKey(root, key_path, 0, winreg.KEY_ALL_ACCESS) as key:
            subs = [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
        for sub in subs:
            _delete_tree(root, key_path + "\\" + sub)
        winreg.DeleteKey(root, key_path)
    except OSError:
        pass


def register_open_with(target: Path, enabled: bool) -> None:
    """Register OpenPdfPad in Windows' 'Open with' (打开方式) list for .pdf files."""
    import winreg

    exe = target / "OpenPdfPad.exe"
    if enabled:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, APP_REG_KEY + r"\shell\open\command", 0, winreg.KEY_ALL_ACCESS) as key:
            _set_value(key, "", f'"{exe}" "%1"')
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, APP_REG_KEY, 0, winreg.KEY_ALL_ACCESS) as key:
            _set_value(key, "FriendlyAppName", "OpenPdfPad")
            _set_value(key, "ApplicationDescription", "开源轻量 PDF 编辑器")
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, APP_REG_KEY + r"\SupportedTypes", 0, winreg.KEY_ALL_ACCESS) as key:
            _set_value(key, ".pdf", "")
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, APP_REG_KEY + r"\DefaultIcon", 0, winreg.KEY_ALL_ACCESS) as key:
            _set_value(key, "", f"{exe},0")

        # ProgID entry ensures the app is recognised as a .pdf handler
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, PROGID_KEY, 0, winreg.KEY_ALL_ACCESS) as key:
            _set_value(key, "", "OpenPdfPad PDF Document")
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, PROGID_KEY + r"\DefaultIcon", 0, winreg.KEY_ALL_ACCESS) as key:
            _set_value(key, "", f"{exe},0")
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, PROGID_KEY + r"\shell\open\command", 0, winreg.KEY_ALL_ACCESS) as key:
            _set_value(key, "", f'"{exe}" "%1"')
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, OPEN_WITH_PROGIDS_KEY, 0, winreg.KEY_ALL_ACCESS) as key:
            _set_value(key, "OpenPdfPad.pdf", "")

        # Add to FileExts\.pdf\OpenWithList and put at the front of MRUList
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, OPEN_WITH_LIST_KEY, 0, winreg.KEY_ALL_ACCESS) as key:
            entries = {}
            for i in range(winreg.QueryInfoKey(key)[1]):
                name, value, _ = winreg.EnumValue(key, i)
                entries[name] = value
            letter = next((k for k, v in entries.items() if k != "MRUList" and str(v).lower() == "openpdfpad.exe"), None)
            if letter is None:
                used = {k for k in entries if k != "MRUList"}
                letter = next((c for c in "abcdefghijklmnopqrstuvwxyz" if c not in used), "i")
                _set_value(key, letter, "OpenPdfPad.exe")
            mru = str(entries.get("MRUList", ""))
            mru = letter + "".join(c for c in mru if c != letter)
            _set_value(key, "MRUList", mru[:26])
    else:
        _delete_tree(winreg.HKEY_CURRENT_USER, APP_REG_KEY)
        _delete_tree(winreg.HKEY_CURRENT_USER, PROGID_KEY)
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, OPEN_WITH_PROGIDS_KEY, 0, winreg.KEY_ALL_ACCESS) as key:
                winreg.DeleteValue(key, "OpenPdfPad.pdf")
        except OSError:
            pass
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, OPEN_WITH_LIST_KEY, 0, winreg.KEY_ALL_ACCESS) as key:
                mru = ""
                target_letter = None
                for i in range(winreg.QueryInfoKey(key)[1]):
                    name, value, _ = winreg.EnumValue(key, i)
                    if name == "MRUList":
                        mru = str(value)
                    elif str(value).lower() == "openpdfpad.exe":
                        target_letter = name
                if target_letter:
                    winreg.DeleteValue(key, target_letter)
                    _set_value(key, "MRUList", "".join(c for c in mru if c != target_letter))
        except OSError:
            pass


def register_context_menu(target: Path, enabled: bool) -> None:
    import winreg

    key_path = CONTEXT_KEY
    if enabled:
        exe = target / "OpenPdfPad.exe"
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS) as key:
            _set_value(key, "", "使用 OpenPdfPad 编辑")
            _set_value(key, "Icon", f"{exe},0")
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key_path + r"\command", 0, winreg.KEY_ALL_ACCESS) as key:
            _set_value(key, "", f'"{exe}" "%1"')
    else:
        _delete_tree(winreg.HKEY_CURRENT_USER, key_path)
    register_open_with(target, enabled)
    notify_shell()


def register_system_context_menu(target: Path, enabled: bool) -> None:
    """可选：以管理员权限写入 HKLM，保证 Explorer 右键主菜单一定显示本项。"""
    import winreg

    if enabled:
        exe = target / "OpenPdfPad.exe"
        with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, SYSTEM_CONTEXT_KEY, 0, winreg.KEY_ALL_ACCESS) as key:
            _set_value(key, "", "使用 OpenPdfPad 编辑")
            _set_value(key, "Icon", f"{exe},0")
        with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, SYSTEM_CONTEXT_KEY + r"\command", 0, winreg.KEY_ALL_ACCESS) as key:
            _set_value(key, "", f'"{exe}" "%1"')
    else:
        _delete_tree(winreg.HKEY_LOCAL_MACHINE, SYSTEM_CONTEXT_KEY)
    notify_shell()


def register_uninstall_entry(target: Path) -> None:
    import winreg

    exe = target / "OpenPdfPad.exe"
    uninstaller = target / "uninstall.exe"
    with _reg_open(True) as key:
        _set_value(key, "DisplayName", f"{APP_NAME} {APP_VERSION}")
        _set_value(key, "DisplayVersion", APP_VERSION)
        _set_value(key, "Publisher", APP_NAME)
        _set_value(key, "DisplayIcon", f"{exe},0")
        _set_value(key, "InstallLocation", str(target))
        _set_value(key, "UninstallString", f'"{uninstaller}"')
        _set_value(key, "QuietUninstallString", f'"{uninstaller}" /S')
        _set_value(key, "NoModify", "1")
        _set_value(key, "NoRepair", "1")


def remove_uninstall_entry() -> None:
    import winreg

    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
    except OSError:
        pass


def notify_shell() -> None:
    try:
        ctypes.windll.shell32.SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None)
    except (AttributeError, OSError):
        pass


def resource_path(name: str) -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / name  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent / name


def stop_running_app() -> None:
    subprocess.run(["taskkill", "/F", "/IM", "OpenPdfPad.exe"], capture_output=True, check=False)
