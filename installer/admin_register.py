"""以管理员权限注册/清理系统级 PDF 右键菜单（HKLM）。"""

from __future__ import annotations

import ctypes
import sys

from win_install import default_install_dir, register_system_context_menu

MB_ICONINFORMATION = 0x00000040
MB_ICONWARNING = 0x00000030


def main() -> int:
    remove = "/remove" in sys.argv[1:]
    if not ctypes.windll.shell32.IsUserAnAdmin():
        ctypes.windll.user32.MessageBoxW(
            None, "注册系统右键菜单需要管理员权限，已取消。", "OpenPdfPad", MB_ICONWARNING
        )
        return 1
    target = default_install_dir()
    register_system_context_menu(target, not remove)
    ctypes.windll.user32.MessageBoxW(
        None,
        "已注册「使用 OpenPdfPad 编辑」到系统 PDF 右键菜单。" if not remove
        else "已移除系统级 PDF 右键菜单项。",
        "OpenPdfPad",
        MB_ICONINFORMATION,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
