"""跨平台主窗口：简洁的 Adobe 式单视图 PDF 编辑器（Windows 11 / macOS）。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QImage, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QColorDialog,
    QDockWidget,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .canvas import PdfCanvas
from .constants import (
    APP_TITLE,
    DEFAULT_FONT_SIZE,
    DEFAULT_TEXT_COLOR,
    TOOL_EDIT,
    TOOL_HIGHLIGHT,
    TOOL_INK,
    TOOL_TEXT,
)
from .pdf_document import PdfDocument
from .theme import apply_dwm_window_effects, apply_theme

DPI_SCALE = 96.0 / 72.0

TOOL_LABELS = {
    TOOL_EDIT: "编辑 PDF",
    TOOL_TEXT: "添加文字",
    TOOL_HIGHLIGHT: "高亮",
    TOOL_INK: "画笔",
}

TOOL_HINTS = {
    TOOL_EDIT: "单击选中编辑框；拖动框体移动（Shift 水平/垂直吸附对齐），拖 8 个控制点调整大小；再次单击改字，Enter 换行，Ctrl+Enter 提交",
    TOOL_TEXT: "在页面任意位置点击，输入文字后按 Enter 插入",
    TOOL_HIGHLIGHT: "按住左键拖框高亮文字区域",
    TOOL_INK: "按住左键自由手绘批注",
}


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.document = PdfDocument()
        # Acrobat 默认浅色界面 + 浅灰文档区，避免深浅割裂
        self.dark_mode = False
        self._zoom = 1.0
        self._text_color = DEFAULT_TEXT_COLOR
        self._thumb_pixmaps: list = []

        self.setWindowTitle(APP_TITLE)
        self.resize(1380, 900)
        self.setAcceptDrops(True)

        self._build_ui()
        self._build_actions()
        self._apply_theme()
        self.set_tool(TOOL_EDIT)
        self._update_state()
        QTimer.singleShot(0, self.fit_width)

    # ---------- 界面搭建 ----------

    def _build_ui(self) -> None:
        self.canvas = PdfCanvas()
        self.canvas.edited.connect(self._on_edited)
        self.canvas.zoom_requested.connect(self.step_zoom)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(False)
        self.scroll.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidget(self.canvas)
        self.setCentralWidget(self.scroll)

        # 页面缩略图默认隐藏，需要时可从「视图」菜单打开
        self.thumb_list = QListWidget()
        self.thumb_list.setViewMode(QListWidget.IconMode)
        self.thumb_list.setIconSize(QSize(96, 136))
        self.thumb_list.setResizeMode(QListWidget.Adjust)
        self.thumb_list.setMovement(QListWidget.Static)
        self.thumb_list.setSpacing(6)
        self.thumb_list.itemClicked.connect(self._on_thumb_clicked)
        dock = QDockWidget("页面", self)
        dock.setObjectName("pagesDock")
        dock.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        dock.setMinimumWidth(140)
        dock.setWidget(self.thumb_list)
        self.addDockWidget(Qt.LeftDockWidgetArea, dock)
        self.pages_dock = dock
        dock.hide()

        self.status_hint = QLabel("")
        self.status_page = QLabel("")
        self.status_zoom = QLabel("100%")
        self.statusBar().addWidget(self.status_hint, 1)
        self.statusBar().addPermanentWidget(self.status_page)
        self.statusBar().addPermanentWidget(self.status_zoom)

    def _build_actions(self) -> None:
        bar = self.menuBar()
        file_menu = bar.addMenu("文件")
        edit_menu = bar.addMenu("编辑")
        view_menu = bar.addMenu("视图")
        help_menu = bar.addMenu("帮助")

        tb = QToolBar("主工具栏")
        tb.setMovable(False)
        tb.setIconSize(QSize(16, 16))
        self.addToolBar(tb)

        def action(
            menu,
            text: str,
            slot,
            shortcut: str | None = None,
            toolbar: bool = False,
            checkable: bool = False,
            short: str | None = None,
        ) -> QAction:
            act = QAction(text, self)
            if shortcut:
                act.setShortcut(QKeySequence(shortcut))
            act.triggered.connect(slot)
            act.setCheckable(checkable)
            menu.addAction(act)
            if toolbar:
                if short:
                    act.setText(short)
                tb.addAction(act)
                act.setToolTip(text)
            return act

        action(file_menu, "新建空白 PDF", self.new_document, "Ctrl+N", True, short="新建")
        action(file_menu, "打开 PDF…", self.open_dialog, "Ctrl+O", True, short="打开")
        action(file_menu, "保存", self.save, "Ctrl+S", True, short="保存")
        action(file_menu, "另存为…", self.save_as, "Ctrl+Shift+S", True, short="另存为")
        file_menu.addSeparator()
        action(file_menu, "退出", self.close, "Alt+F4")

        self.undo_act = action(edit_menu, "撤销", self.undo, "Ctrl+Z", True, short="撤销")
        self.redo_act = action(edit_menu, "重做", self.redo, "Ctrl+Y", True, short="重做")
        tb.addSeparator()

        tool_menu = edit_menu.addMenu("编辑工具")
        self.tool_group = QActionGroup(self)
        self.tool_group.setExclusive(True)
        self.tool_actions: dict[str, QAction] = {}
        for key, label in TOOL_LABELS.items():
            act = QAction(label, self)
            act.setCheckable(True)
            act.setChecked(key == TOOL_EDIT)
            act.triggered.connect(lambda checked=False, k=key: self.set_tool(k))
            self.tool_group.addAction(act)
            tool_menu.addAction(act)
            act.setText(label)
            act.setToolTip(label + " — " + TOOL_HINTS[key])
            tb.addAction(act)
            self.tool_actions[key] = act
        tb.addSeparator()

        # 紧凑的格式控件：字号 + 颜色（替代右侧大面板）
        tb.addWidget(QLabel("字号"))
        self.font_spin = QSpinBox()
        self.font_spin.setRange(6, 72)
        self.font_spin.setValue(DEFAULT_FONT_SIZE)
        self.font_spin.setSuffix(" pt")
        self.font_spin.setFixedWidth(82)
        self.font_spin.valueChanged.connect(self._on_font_size_changed)
        tb.addWidget(self.font_spin)

        self.color_btn = QPushButton("颜色")
        self.color_btn.setObjectName("colorButton")
        self.color_btn.setToolTip("设置新文字颜色")
        self.color_btn.clicked.connect(self._pick_color)
        tb.addWidget(self.color_btn)
        tb.addSeparator()

        action(view_menu, "放大", lambda: self.step_zoom(1), "Ctrl+=", True, short="＋")
        action(view_menu, "缩小", lambda: self.step_zoom(-1), "Ctrl+-", True, short="－")
        self.zoom_label = QLabel("100%")
        self.zoom_label.setFixedWidth(46)
        self.zoom_label.setAlignment(Qt.AlignHCenter)
        tb.addWidget(self.zoom_label)
        action(view_menu, "适应宽度", self.fit_width, "Ctrl+0", True, short="适应宽度")
        tb.addSeparator()

        self.prev_btn = QPushButton("‹")
        self.prev_btn.setToolTip("上一页")
        self.prev_btn.setFixedWidth(28)
        self.prev_btn.clicked.connect(lambda: self.go_page(self.canvas.page_index - 1))
        tb.addWidget(self.prev_btn)
        self.page_label = QLabel("1 / 1")
        self.page_label.setFixedWidth(52)
        self.page_label.setAlignment(Qt.AlignHCenter)
        tb.addWidget(self.page_label)
        self.next_btn = QPushButton("›")
        self.next_btn.setToolTip("下一页")
        self.next_btn.setFixedWidth(28)
        self.next_btn.clicked.connect(lambda: self.go_page(self.canvas.page_index + 1))
        tb.addWidget(self.next_btn)
        tb.addSeparator()

        self.theme_act = action(
            view_menu, "切换深色 / 浅色主题", self.toggle_theme, None, False, short="主题"
        )
        self.pages_act = action(
            view_menu, "显示页面缩略图", self._toggle_pages, None, False, checkable=True
        )
        self.boxes_act = action(
            view_menu, "显示所有文本框外框", self._toggle_boxes, None, True, checkable=True
        )
        view_menu.addSeparator()
        action(view_menu, "顺时针旋转当前页", self.rotate_page, "Ctrl+R")
        action(view_menu, "在下方插入空白页", self.insert_page, "Ctrl+Insert")
        action(view_menu, "删除当前页", self.delete_page, "Ctrl+Delete")

        action(help_menu, "关于 OpenPdfPad", self.about)

    def _apply_theme(self) -> None:
        apply_theme(QApplication.instance(), self.dark_mode)
        self.theme_act.setText("切换浅色主题" if self.dark_mode else "切换深色主题")
        QTimer.singleShot(0, self._apply_dwm)

    def _apply_dwm(self) -> None:
        apply_dwm_window_effects(int(self.winId()), self.dark_mode)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        QTimer.singleShot(0, self._apply_dwm)

    def toggle_theme(self) -> None:
        self.dark_mode = not self.dark_mode
        self._apply_theme()

    def _toggle_pages(self, checked: bool) -> None:
        self.pages_dock.setVisible(checked)

    def _toggle_boxes(self, checked: bool) -> None:
        self.canvas.set_show_boxes(checked)

    # ---------- 文档操作 ----------

    def new_document(self) -> None:
        self.document.new()
        self.canvas.set_document(self.document, 0)
        self._title_changed()
        self._update_state()
        QTimer.singleShot(0, self.fit_width)

    def open_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "打开 PDF", "", "PDF 文件 (*.pdf);;所有文件 (*.*)"
        )
        if path:
            self.open_file(path)

    def open_file(self, path: str) -> None:
        try:
            self.document.open(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "打开失败", f"无法打开 PDF：\n{exc}")
            return
        self.canvas.set_document(self.document, 0)
        self._title_changed()
        self._update_state()
        self.status_hint.setText(path)
        QTimer.singleShot(0, self.fit_width)

    def save(self) -> None:
        if self.document.path and self.document.dirty:
            try:
                self.document.save_as(self.document.path)
                self._update_state()
                self.status_hint.setText("已保存：" + self.document.path)
            except Exception as exc:  # noqa: BLE001
                box = QMessageBox(self)
                box.setWindowTitle("保存失败")
                box.setIcon(QMessageBox.Warning)
                box.setText(str(exc))
                save_as_btn = box.addButton("另存为…", QMessageBox.ActionRole)
                box.addButton(QMessageBox.Ok)
                box.exec()
                if box.clickedButton() is save_as_btn:
                    self.save_as()
        else:
            self.save_as()

    def save_as(self) -> None:
        if self.document.page_count == 0:
            return
        suggested = self.document.path or str(Path.home() / "未命名.pdf")
        path, _ = QFileDialog.getSaveFileName(self, "另存为 PDF", suggested, "PDF 文件 (*.pdf)")
        if not path:
            return
        try:
            self.document.save_as(path)
            self._title_changed()
            self._update_state()
            self.status_hint.setText("已保存：" + self.document.path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "保存失败", str(exc))

    def undo(self) -> None:
        if self.document.undo():
            self.canvas.set_document(self.document, self.canvas.page_index)
            self._update_state()
            self.status_hint.setText("已撤销")

    def redo(self) -> None:
        if self.document.redo():
            self.canvas.set_document(self.document, self.canvas.page_index)
            self._update_state()
            self.status_hint.setText("已重做")

    def set_tool(self, tool: str) -> None:
        self.canvas.set_tool(tool)
        for key, act in self.tool_actions.items():
            act.setChecked(key == tool)
        self.status_hint.setText(f"{TOOL_LABELS[tool]}：{TOOL_HINTS[tool]}")

    def _on_font_size_changed(self, value: int) -> None:
        self.canvas.set_font_size(value)

    def _pick_color(self) -> None:
        current = QColor(
            int(self._text_color[0] * 255),
            int(self._text_color[1] * 255),
            int(self._text_color[2] * 255),
        )
        color = QColorDialog.getColor(current, self, "选择文字颜色")
        if color.isValid():
            self._text_color = (color.redF(), color.greenF(), color.blueF())
            self.canvas.set_text_color(self._text_color)
            self.color_btn.setStyleSheet(
                f"QPushButton#colorButton {{ color: {color.name()}; font-weight: bold; }}"
            )

    def step_zoom(self, direction: int) -> None:
        self._zoom = max(0.25, min(4.0, round(self._zoom + direction * 0.15, 2)))
        self.canvas.set_zoom(self._zoom)
        self._update_zoom_label()

    def fit_width(self) -> None:
        if self.document.page_count == 0:
            return
        page_w, _ = self.document.page_size(self.canvas.page_index)
        available = self.scroll.viewport().width() - 72
        self._zoom = max(0.25, min(2.5, round(available / (page_w * DPI_SCALE), 2)))
        self.canvas.set_zoom(self._zoom)
        self._update_zoom_label()

    def _update_zoom_label(self) -> None:
        text = f"{int(self._zoom * 100)}%"
        self.zoom_label.setText(text)
        self.status_zoom.setText(text)

    def go_page(self, index: int) -> None:
        if self.document.page_count == 0:
            return
        index = max(0, min(index, self.document.page_count - 1))
        self.canvas.set_page_index(index)
        self._update_state()

    def rotate_page(self) -> None:
        if self.document.page_count == 0:
            return
        self.document.rotate_page(self.canvas.page_index, 90)
        self.canvas.refresh()
        self._render_thumbnails()
        self._update_state()

    def insert_page(self) -> None:
        if self.document.page_count == 0:
            return
        self.document.insert_blank_page(self.canvas.page_index)
        self.canvas.set_page_index(self.canvas.page_index)
        self._render_thumbnails()
        self._update_state()

    def delete_page(self) -> None:
        if self.document.page_count <= 1:
            return
        try:
            self.document.delete_page(self.canvas.page_index)
        except ValueError as exc:
            QMessageBox.warning(self, "无法删除", str(exc))
            return
        self.canvas.page_index = min(self.canvas.page_index, self.document.page_count - 1)
        self.canvas.set_document(self.document, self.canvas.page_index)
        self._render_thumbnails()
        self._update_state()

    def _on_edited(self, message: str) -> None:
        # 画布已在提交时按文档版本号刷新，这里只在确实过期时补刷，避免整页重复渲染
        self.canvas.refresh_if_needed()
        self._update_state()
        self.status_hint.setText(message)

    def _title_changed(self) -> None:
        name = Path(self.document.path).name if self.document.path else "未命名.pdf"
        self.setWindowTitle(f"{name} — {APP_TITLE}")

    def _update_state(self) -> None:
        has_doc = self.document.page_count > 0
        self.undo_act.setEnabled(self.document.can_undo)
        self.redo_act.setEnabled(self.document.can_redo)
        for act in self.tool_actions.values():
            act.setEnabled(has_doc)
        if has_doc:
            page = self.canvas.page_index + 1
            total = self.document.page_count
            self.page_label.setText(f"{page} / {total}")
            self.status_page.setText(f"第 {page} / {total} 页")
            self.prev_btn.setEnabled(page > 1)
            self.next_btn.setEnabled(page < total)
        else:
            self.page_label.setText("1 / 1")
            self.status_page.setText("")
            self.prev_btn.setEnabled(False)
            self.next_btn.setEnabled(False)
        self._render_thumbnails()

    def _render_thumbnails(self) -> None:
        if not self.pages_dock.isVisible():
            return
        current = self.canvas.page_index
        self.thumb_list.blockSignals(True)
        self.thumb_list.clear()
        self._thumb_pixmaps = []
        if self.document.page_count > 0:
            for i in range(self.document.page_count):
                pix = self.document.render_pixmap(i, 0.18)
                self._thumb_pixmaps.append(pix)
                qimg = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
                item = QListWidgetItem(f"第 {i + 1} 页")
                item.setIcon(QIcon(QPixmap.fromImage(qimg)))
                item.setTextAlignment(Qt.AlignHCenter)
                item.setData(Qt.UserRole, i)
                self.thumb_list.addItem(item)
            self.thumb_list.setCurrentRow(current)
        self.thumb_list.blockSignals(False)

    def _on_thumb_clicked(self, item: QListWidgetItem) -> None:
        self.go_page(item.data(Qt.UserRole))

    # ---------- 拖放与关闭 ----------

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.toLocalFile().lower().endswith(".pdf"):
                    event.acceptProposedAction()
                    return

    def dropEvent(self, event) -> None:  # noqa: N802
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path.lower().endswith(".pdf"):
                self.open_file(path)
                return

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.document.dirty:
            answer = QMessageBox.question(
                self,
                "保存更改",
                "当前文档有未保存的修改，是否保存？",
                QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            )
            if answer == QMessageBox.Save:
                self.save()
                if self.document.dirty:
                    event.ignore()
                    return
            elif answer == QMessageBox.Cancel:
                event.ignore()
                return
        self.document.close()
        event.accept()

    def about(self) -> None:
        QMessageBox.about(
            self,
            "关于 OpenPdfPad",
            f"OpenPdfPad v{__version__}\n\n"
            "开源、无授权弹窗的轻量 PDF 编辑器，适配 Windows 11 与 macOS。\n"
            "基于 PySide6 (LGPL) 与 PyMuPDF (AGPL-3.0)，以 AGPL-3.0 协议开源。",
        )
