"""OpenPdfPad Windows 安装程序（每用户安装，无需管理员权限）。"""

from __future__ import annotations

import ctypes
import shutil
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from win_install import (
    APP_NAME,
    APP_VERSION,
    default_install_dir,
    install_shortcuts,
    notify_shell,
    register_context_menu,
    register_uninstall_entry,
    resource_path,
)


def parse_args(argv: list[str]) -> dict:
    opts = {
        "silent": False,
        "dir": None,
        "context": True,
        "desktop": True,
        "start_menu": True,
    }
    for arg in argv[1:]:
        low = arg.lower()
        if low in ("/s", "/silent", "--silent"):
            opts["silent"] = True
        elif low.startswith("/dir="):
            opts["dir"] = arg.split("=", 1)[1].strip('"')
        elif low == "/nocontextmenu":
            opts["context"] = False
        elif low == "/nodesktop":
            opts["desktop"] = False
        elif low == "/nostartmenu":
            opts["start_menu"] = False
    return opts


def embedded_file(name: str, fallback: Path) -> Path:
    if getattr(sys, "frozen", False):
        return resource_path(name)
    return fallback


def elevate_system_context(target: Path) -> bool:
    """请求 UAC，以管理员身份写入 HKLM 系统级右键菜单。"""
    helper = embedded_file("admin_register.exe", Path(__file__).resolve().parent / "admin_register.exe")
    if not helper.exists():
        return False
    rc = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", str(helper), None, str(target), 1
    )
    return int(rc) > 32


def do_install(
    target: Path,
    desktop: bool,
    start_menu: bool,
    context: bool,
    progress=None,
    system_context: bool = False,
) -> None:
    root = Path(__file__).resolve().parent.parent
    main_exe = embedded_file("OpenPdfPad.exe", root / "dist" / "OpenPdfPad.exe")
    uninstall_exe = embedded_file("uninstall.exe", root / "installer_build" / "uninstall.exe")
    if not main_exe.exists():
        raise FileNotFoundError(f"找不到主程序：{main_exe}")

    target.mkdir(parents=True, exist_ok=True)
    if progress:
        progress.setValue(15)
    shutil.copyfile(main_exe, target / "OpenPdfPad.exe")
    if uninstall_exe.exists():
        shutil.copyfile(uninstall_exe, target / "uninstall.exe")
    helper = embedded_file("admin_register.exe", Path(__file__).resolve().parent / "admin_register.exe")
    if helper.exists():
        shutil.copyfile(helper, target / "admin_register.exe")
    if progress:
        progress.setValue(65)

    install_shortcuts(target, desktop, start_menu)
    register_context_menu(target, context)
    register_uninstall_entry(target)
    notify_shell()
    if system_context and context:
        elevate_system_context(target)
    if progress:
        progress.setValue(100)


class SetupWindow(QWidget):
    def __init__(self, opts: dict) -> None:
        super().__init__()
        self.opts = opts
        self.setWindowTitle(f"安装 {APP_NAME} {APP_VERSION}")
        self.setFixedWidth(520)
        icon_path = resource_path("app_icon.ico")
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 22)
        layout.setSpacing(12)

        header = QHBoxLayout()
        logo = QLabel()
        if icon_path.exists():
            logo.setPixmap(QPixmap(str(icon_path)).scaled(56, 56, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        header.addWidget(logo)
        title_box = QVBoxLayout()
        title = QLabel(f"安装 {APP_NAME}")
        title.setStyleSheet("font-size:20px; font-weight:600; color:#1A1A1A;")
        sub = QLabel("开源、无授权弹窗的轻量 PDF 编辑器 · Windows 11")
        sub.setStyleSheet("font-size:12px; color:#666666;")
        title_box.addWidget(title)
        title_box.addWidget(sub)
        header.addLayout(title_box)
        header.addStretch()
        layout.addLayout(header)

        layout.addWidget(self._hr())
        layout.addWidget(QLabel("安装位置："))
        path_row = QHBoxLayout()
        self.path_edit = QLabel()
        self.path_edit.setStyleSheet(
            "background:#F5F7FA; border:1px solid #D5DCE6; border-radius:6px; "
            "padding:8px 10px; font-size:12px; color:#1A1A1A;"
        )
        self.path_edit.setText(str(Path(opts["dir"]) if opts["dir"] else default_install_dir()))
        self.path_edit.setWordWrap(True)
        path_row.addWidget(self.path_edit, 1)
        browse = QPushButton("浏览…")
        browse.clicked.connect(self._browse)
        path_row.addWidget(browse)
        layout.addLayout(path_row)

        layout.addWidget(self._hr())
        self.chk_context = QCheckBox("在 PDF 右键菜单添加「使用 OpenPdfPad 编辑」")
        self.chk_context.setChecked(opts["context"])
        self.chk_system = QCheckBox("以管理员身份注册到系统右键菜单（确保主菜单直接可见）")
        self.chk_system.setChecked(False)
        self.chk_desktop = QCheckBox("创建桌面快捷方式")
        self.chk_desktop.setChecked(opts["desktop"])
        self.chk_start = QCheckBox("创建开始菜单快捷方式")
        self.chk_start.setChecked(opts["start_menu"])
        layout.addWidget(self.chk_context)
        layout.addWidget(self.chk_system)
        layout.addWidget(self.chk_desktop)
        layout.addWidget(self.chk_start)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setVisible(False)
        layout.addWidget(self.progress)

        self.status = QLabel("")
        self.status.setStyleSheet("font-size:12px; color:#0A6CD4;")
        layout.addWidget(self.status)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.clicked.connect(self.close)
        self.install_btn = QPushButton("安装")
        self.install_btn.setObjectName("primary")
        self.install_btn.setDefault(True)
        self.install_btn.clicked.connect(self._run)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.install_btn)
        layout.addLayout(btn_row)

        self.setStyleSheet(
            "QWidget{font-family:'Segoe UI','Microsoft YaHei UI',sans-serif;}"
            "QPushButton{padding:7px 18px; border:1px solid #D0D7E2; border-radius:6px;"
            " background:#FFFFFF; color:#1A1A1A; font-size:13px;}"
            "QPushButton:hover{background:#F2F6FC;}"
            "QPushButton#primary{background:#1473E6; border-color:#1473E6; color:#FFFFFF;}"
            "QPushButton#primary:hover{background:#0D66D0;}"
            "QPushButton:disabled{background:#E8ECF2; color:#8A95A5; border-color:#DDE3EC;}"
            "QCheckBox{font-size:13px; color:#222222; spacing:8px;}"
            "QProgressBar{border:1px solid #D5DCE6; border-radius:5px; height:10px;"
            " background:#F3F6FA; text-align:center;}"
            "QProgressBar::chunk{background:#1473E6; border-radius:4px;}"
        )

    @staticmethod
    def _hr() -> QLabel:
        line = QLabel()
        line.setFixedHeight(1)
        line.setStyleSheet("background:#E4E8EF;")
        return line

    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择安装文件夹", self.path_edit.text())
        if folder:
            self.path_edit.setText(folder)

    def _run(self) -> None:
        self.install_btn.setEnabled(False)
        self.cancel_btn.setEnabled(False)
        self.chk_context.setEnabled(False)
        self.chk_system.setEnabled(False)
        self.chk_desktop.setEnabled(False)
        self.chk_start.setEnabled(False)
        self.progress.setVisible(True)
        self.status.setText("正在安装，请稍候…")
        QApplication.processEvents()
        try:
            do_install(
                Path(self.path_edit.text()),
                self.chk_desktop.isChecked(),
                self.chk_start.isChecked(),
                self.chk_context.isChecked(),
                self.progress,
                system_context=self.chk_system.isChecked(),
            )
        except Exception as exc:  # noqa: BLE001
            self.status.setText(f"安装失败：{exc}")
            self.install_btn.setEnabled(True)
            self.cancel_btn.setEnabled(True)
            return
        msg = "安装完成！已注册 PDF 右键菜单与「打开方式」。"
        if self.chk_system.isChecked():
            msg += " 请在弹出的 UAC 提示中确认以完成系统级右键注册。"
        self.status.setText(msg)
        self.install_btn.setText("完成")
        self.install_btn.setEnabled(True)
        self.install_btn.clicked.disconnect()
        self.install_btn.clicked.connect(self.close)
        self.cancel_btn.hide()


def main() -> int:
    opts = parse_args(sys.argv)
    target = Path(opts["dir"]) if opts["dir"] else default_install_dir()
    if opts["silent"]:
        do_install(target, opts["desktop"], opts["start_menu"], opts["context"])
        return 0

    from PySide6.QtCore import Qt as _Qt

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        _Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    icon_path = resource_path("app_icon.ico")
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    window = SetupWindow(opts)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
