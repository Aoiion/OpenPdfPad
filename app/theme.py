"""跨平台主题适配：高 DPI、系统深浅色检测、Fluent 风格 QSS 与 Windows DWM 效果。"""

from __future__ import annotations

import ctypes
import subprocess
import sys

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

LIGHT_PALETTE = {
    "bg": "#F3F3F3",
    "surface": "#FFFFFF",
    "surface_alt": "#E9E9E9",
    "toolbar": "#FBFBFB",
    "border": "#D4D4D4",
    "text": "#1B1B1B",
    "muted": "#616161",
    "accent": "#0067C0",
    "accent_hover": "#005A9E",
    "accent_text": "#FFFFFF",
    "selection": "#CCE4FF",
    "selection_text": "#1B1B1B",
    "canvas_bg": "#F0F0F0",
}

DARK_PALETTE = {
    "bg": "#202020",
    "surface": "#2B2B2B",
    "surface_alt": "#333333",
    "toolbar": "#252525",
    "border": "#3F3F3F",
    "text": "#F5F5F5",
    "muted": "#A8A8A8",
    "accent": "#4CC2FF",
    "accent_hover": "#6BCBFF",
    "accent_text": "#0B1B26",
    "selection": "#264F78",
    "selection_text": "#F5F5F5",
    "canvas_bg": "#2E2E2E",
}

QSS_TEMPLATE = """
QMainWindow, QWidget#root {{
    background: {bg};
    color: {text};
}}
QMenuBar {{
    background: {toolbar};
    color: {text};
    border-bottom: 1px solid {border};
    padding: 2px 6px;
}}
QMenuBar::item {{
    background: transparent;
    padding: 5px 10px;
    border-radius: 5px;
}}
QMenuBar::item:selected {{ background: {surface_alt}; }}
QMenu {{
    background: {surface};
    color: {text};
    border: 1px solid {border};
    border-radius: 8px;
    padding: 6px;
}}
QMenu::item {{ padding: 6px 26px; border-radius: 5px; }}
QMenu::item:selected {{ background: {selection}; }}
QToolBar {{
    background: {toolbar};
    border-bottom: 1px solid {border};
    spacing: 3px;
    padding: 4px 8px;
}}
QToolButton, QPushButton {{
    background: transparent;
    color: {text};
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 5px 9px;
    font-size: 13px;
}}
QToolButton:hover, QPushButton:hover {{
    background: {surface_alt};
    border-color: {border};
}}
QToolButton:checked, QPushButton:checked {{
    background: {accent};
    color: {accent_text};
    border-color: {accent};
}}
QToolButton:disabled, QPushButton:disabled {{
    color: {muted};
    background: transparent;
    border-color: transparent;
}}
QPushButton#primary {{
    background: {accent};
    color: {accent_text};
    border: 1px solid {accent};
}}
QPushButton#primary:hover {{ background: {accent_hover}; }}
QLabel {{ color: {text}; font-size: 13px; }}
QLabel#muted {{ color: {muted}; }}
QDockWidget {{
    titlebar-close-icon: none;
    color: {text};
    background: {bg};
}}
QDockWidget::title {{
    background: {toolbar};
    border-bottom: 1px solid {border};
    padding: 6px 10px;
    text-align: left;
}}
QListWidget {{
    background: {surface};
    color: {text};
    border: none;
    outline: none;
}}
QListWidget::item {{
    border-radius: 6px;
    padding: 6px;
    margin: 2px 4px;
}}
QListWidget::item:selected {{ background: {selection}; }}
QScrollArea {{ background: {canvas_bg}; border: none; }}
QWidget#pdfCanvas {{ background: {canvas_bg}; }}
QStatusBar {{
    background: {toolbar};
    color: {muted};
    border-top: 1px solid {border};
    font-size: 12px;
}}
QStatusBar::item {{ border: none; }}
QSpinBox, QDoubleSpinBox, QLineEdit, QPlainTextEdit, QComboBox {{
    background: {surface};
    color: {text};
    border: 1px solid {border};
    border-radius: 6px;
    padding: 4px 6px;
    selection-background-color: {selection};
}}
QLineEdit#widgetEditor, QPlainTextEdit#pageEditor {{
    background: {surface};
    color: {text};
    border: 1px solid {accent};
    border-radius: 6px;
    padding: 2px 6px;
    font-size: 13px;
    selection-background-color: {selection};
    selection-color: {selection_text};
}}
QPushButton#colorButton {{ color: {text}; font-weight: bold; }}
QSplitter::handle {{ background: {border}; }}
QToolTip {{
    background: {surface};
    color: {text};
    border: 1px solid {border};
    padding: 4px 6px;
}}
"""

# macOS 使用系统强调色、圆角控件与柔和选中态，避免 Fusion 的 Windows 风格观感
MACOS_LIGHT_PALETTE = {
    "bg": "#ECECEF",
    "surface": "#FFFFFF",
    "surface_alt": "#E5E5EA",
    "toolbar": "#F6F6F8",
    "border": "#D1D1D6",
    "control_border": "#C6C6C8",
    "text": "#1C1C1E",
    "muted": "#6E6E73",
    "accent": "#007AFF",
    "accent_hover": "#0066D6",
    "accent_text": "#FFFFFF",
    "accent_soft": "#E8F2FF",
    "accent_soft_border": "#B9D8FF",
    "selection": "#007AFF",
    "selection_text": "#FFFFFF",
    "canvas_bg": "#E8E8ED",
}

MACOS_DARK_PALETTE = {
    "bg": "#1E1E20",
    "surface": "#2C2C2E",
    "surface_alt": "#3A3A3C",
    "toolbar": "#28282A",
    "border": "#3A3A3C",
    "control_border": "#48484A",
    "text": "#F5F5F7",
    "muted": "#98989D",
    "accent": "#0A84FF",
    "accent_hover": "#409CFF",
    "accent_text": "#FFFFFF",
    "accent_soft": "#1C3A5E",
    "accent_soft_border": "#0A84FF",
    "selection": "#0A84FF",
    "selection_text": "#FFFFFF",
    "canvas_bg": "#1C1C1E",
}

MACOS_QSS_TEMPLATE = """
QMainWindow, QWidget#root {{
    background: {bg};
    color: {text};
    font-family: -apple-system, "SF Pro Text", "PingFang SC", sans-serif;
}}
QMenuBar {{
    background: {toolbar};
    color: {text};
    border-bottom: 1px solid {border};
    padding: 2px 8px;
}}
QMenuBar::item {{ background: transparent; padding: 5px 11px; border-radius: 5px; }}
QMenuBar::item:selected {{ background: {surface_alt}; }}
QMenu {{
    background: {surface};
    color: {text};
    border: 1px solid {border};
    border-radius: 8px;
    padding: 6px;
}}
QMenu::item {{ padding: 6px 26px; border-radius: 5px; }}
QMenu::item:selected {{ background: {accent}; color: {accent_text}; }}
QToolBar {{
    background: {toolbar};
    border-bottom: 1px solid {border};
    spacing: 4px;
    padding: 5px 10px;
}}
QToolButton, QPushButton {{
    background: transparent;
    color: {text};
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 5px 10px;
    font-size: 13px;
}}
QToolButton:hover, QPushButton:hover {{
    background: {surface_alt};
    border-color: {border};
}}
QToolButton:checked {{
    background: {accent_soft};
    color: {accent};
    border-color: {accent_soft_border};
}}
QPushButton:checked {{
    background: {accent};
    color: {accent_text};
    border-color: {accent};
}}
QToolButton:disabled, QPushButton:disabled {{
    color: {muted};
    background: transparent;
    border-color: transparent;
}}
QPushButton#primary {{
    background: {accent};
    color: {accent_text};
    border: 1px solid {accent};
}}
QPushButton#primary:hover {{ background: {accent_hover}; }}
QLabel {{ color: {text}; font-size: 13px; }}
QLabel#muted {{ color: {muted}; }}
QDockWidget {{ titlebar-close-icon: none; color: {text}; background: {bg}; }}
QDockWidget::title {{
    background: {toolbar};
    border-bottom: 1px solid {border};
    padding: 6px 10px;
    text-align: left;
}}
QListWidget {{ background: {surface}; color: {text}; border: none; outline: none; }}
QListWidget::item {{ border-radius: 6px; padding: 6px; margin: 2px 4px; }}
QListWidget::item:selected {{ background: {accent}; color: {accent_text}; }}
QScrollArea {{ background: {canvas_bg}; border: none; }}
QWidget#pdfCanvas {{ background: {canvas_bg}; }}
QStatusBar {{
    background: {toolbar};
    color: {muted};
    border-top: 1px solid {border};
    font-size: 12px;
}}
QStatusBar::item {{ border: none; }}
QSpinBox, QDoubleSpinBox, QLineEdit, QPlainTextEdit, QComboBox {{
    background: {surface};
    color: {text};
    border: 1px solid {control_border};
    border-radius: 6px;
    padding: 4px 8px;
    selection-background-color: {selection};
    selection-color: {selection_text};
}}
QLineEdit#widgetEditor, QPlainTextEdit#pageEditor {{
    background: {surface};
    color: {text};
    border: 1px solid {accent};
    border-radius: 6px;
    padding: 2px 6px;
    font-size: 13px;
    selection-background-color: {selection};
    selection-color: {selection_text};
}}
QPushButton#colorButton {{ color: {text}; font-weight: bold; }}
QSplitter::handle {{ background: {border}; }}
QToolTip {{
    background: {surface};
    color: {text};
    border: 1px solid {border};
    padding: 4px 6px;
}}
"""


def is_windows() -> bool:
    return sys.platform == "win32"


def windows_uses_light_theme() -> bool:
    """读取 Windows 11 系统应用主题（True=浅色，False=深色）。"""
    if not is_windows():
        return True
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            return bool(winreg.QueryValueEx(key, "AppsUseLightTheme")[0])
    except OSError:
        return True


def system_uses_light_theme() -> bool:
    """读取当前系统的应用主题（True=浅色，False=深色）。"""
    if is_windows():
        return windows_uses_light_theme()
    if sys.platform == "darwin":
        try:
            out = subprocess.check_output(
                ["defaults", "read", "-g", "AppleInterfaceStyle"],
                text=True,
                timeout=2,
            )
            return "dark" not in out.strip().lower()
        except (OSError, subprocess.SubprocessError):
            pass
    app = QApplication.instance()
    if app is not None:
        return app.palette().color(QPalette.Window).lightness() >= 128
    return True


def enable_dpi_awareness() -> None:
    """启用 Per-Monitor V2 DPI 感知；macOS 由 Qt 原生支持 Retina 缩放。"""
    if not is_windows():
        return
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        ctypes.windll.shcore.SetProcessDpiAwarenessContext(-4)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def apply_dwm_window_effects(win_id: int, dark: bool) -> None:
    """Windows 11 原生深色标题栏 + Mica 云母背景（失败则静默退回普通窗口）。"""
    if not is_windows() or not win_id:
        return
    try:
        dwm = ctypes.windll.dwmapi
        immersive = ctypes.c_int(1 if dark else 0)
        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20
        dwm.DwmSetWindowAttribute(
            win_id, 20, ctypes.byref(immersive), ctypes.sizeof(immersive)
        )
        # DWMWA_SYSTEMBACKDROP_TYPE = 38, DWMSBT_MAINWINDOW(Mica) = 2
        backdrop = ctypes.c_int(2)
        dwm.DwmSetWindowAttribute(
            win_id, 38, ctypes.byref(backdrop), ctypes.sizeof(backdrop)
        )
    except Exception:
        pass


def apply_theme(app: QApplication, dark: bool) -> None:
    """应用平台原生风格样式表与配套 QPalette。

    macOS 使用 Qt 原生 macOS 样式 + 系统强调色 QSS，保留原生滚动条、焦点环与字体渲染；
    Windows 沿用 Fluent 风格 QSS。
    """
    macos = sys.platform == "darwin"
    app.setStyle("macOS" if macos else "Fusion")
    if macos:
        palette = MACOS_DARK_PALETTE if dark else MACOS_LIGHT_PALETTE
        qss = MACOS_QSS_TEMPLATE
    else:
        palette = DARK_PALETTE if dark else LIGHT_PALETTE
        qss = QSS_TEMPLATE
    qpal = QPalette()
    qpal.setColor(QPalette.Window, QColor(palette["bg"]))
    qpal.setColor(QPalette.WindowText, QColor(palette["text"]))
    qpal.setColor(QPalette.Base, QColor(palette["surface"]))
    qpal.setColor(QPalette.AlternateBase, QColor(palette["surface_alt"]))
    qpal.setColor(QPalette.ToolTipBase, QColor(palette["surface"]))
    qpal.setColor(QPalette.ToolTipText, QColor(palette["text"]))
    qpal.setColor(QPalette.Text, QColor(palette["text"]))
    qpal.setColor(QPalette.Button, QColor(palette["toolbar"]))
    qpal.setColor(QPalette.ButtonText, QColor(palette["text"]))
    qpal.setColor(QPalette.Highlight, QColor(palette["selection"]))
    qpal.setColor(QPalette.HighlightedText, QColor(palette["selection_text"]))
    app.setPalette(qpal)
    app.setStyleSheet(qss.format(**palette))
