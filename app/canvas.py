"""PDF 页面画布：高分辨率渲染、精确坐标映射与 Adobe 式原位文字编辑。"""

from __future__ import annotations

import sys
import time

import pymupdf as fitz
from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QPolygonF, QTextOption, QWheelEvent
from PySide6.QtWidgets import (
    QGraphicsOpacityEffect,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QWidget,
)

from .constants import (
    DEFAULT_FONT_SIZE,
    DEFAULT_HIGHLIGHT_COLOR,
    DEFAULT_INK_COLOR,
    DEFAULT_TEXT_COLOR,
    TOOL_EDIT,
    TOOL_HIGHLIGHT,
    TOOL_INK,
    TOOL_REPLACE,
    TOOL_TEXT,
)
from .pdf_document import PdfDocument

MARGIN = 32
DPI_SCALE = 96.0 / 72.0
HIT_PAD_X = 1.5   # PDF 点：文字行命中横向容差
HIT_PAD_Y = 3.0   # PDF 点：文字行命中纵向容差（小字号更易点中）
IS_MACOS = sys.platform == "darwin"
ACCENT = QColor(0, 122, 255) if IS_MACOS else QColor(20, 115, 230)
ACCENT_HOVER = QColor(0, 122, 255) if IS_MACOS else QColor(40, 130, 240)
IDLE_BORDER = QColor(199, 199, 204) if IS_MACOS else QColor(190, 202, 218)
FIELD_BORDER = QColor(0, 122, 255, 110) if IS_MACOS else QColor(140, 185, 235)
GUIDE_COLOR = QColor(52, 199, 89) if IS_MACOS else QColor(0, 176, 80)


class _InlineTextEdit(QPlainTextEdit):
    """支持自动换行的内联编辑框，保留 setText()/text() 兼容接口。"""

    def setText(self, value: str) -> None:  # noqa: N802
        self.setPlainText(value)

    def text(self) -> str:
        return self.toPlainText()


class PdfCanvas(QWidget):
    """单页画布，按当前工具处理鼠标交互。"""

    edited = Signal(str)
    zoom_requested = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("pdfCanvas")
        self.document: PdfDocument | None = None
        self.page_index: int = 0
        self.zoom: float = 1.0
        self.tool: str = TOOL_EDIT
        self.font_size: float = DEFAULT_FONT_SIZE
        self.text_color: tuple[float, float, float] = DEFAULT_TEXT_COLOR
        self.ink_color: tuple[float, float, float] = DEFAULT_INK_COLOR

        self._pixmap: fitz.Pixmap | None = None
        self._samples: bytes | None = None
        self._base_image: QImage | None = None
        self._base_pixmap: QPixmap | None = None
        self._page_pixmap: QPixmap | None = None
        self._rendered_key: tuple = ()
        self._dpr: float = 1.0
        self._scale: float = 1.0          # 逻辑像素 / PDF 点
        self._origin: QPoint = QPoint(MARGIN, MARGIN)
        self._widget_boxes: list[tuple[fitz.Rect, dict]] = []
        self._fill_lines: list[tuple[fitz.Rect, dict]] = []
        self._text_lines: list[tuple[fitz.Rect, dict]] = []
        self._text_blocks: list[tuple[fitz.Rect, dict]] = []
        self._show_boxes: bool = False  # 默认保持页面干净，悬停/选中再显示编辑框
        self._align: int = 0
        self._hover_target: tuple[str, int] | None = None
        self._selected: tuple[str, int] | None = None
        self._press_pos: QPointF | None = None
        self._press_target: tuple[str, int] | None = None
        self._box_dragging: bool = False
        self._drag_start_pdf: fitz.Point | None = None
        self._raw_drag_delta: tuple[float, float] = (0.0, 0.0)
        self._drag_delta: tuple[float, float] = (0.0, 0.0)
        self._shift_align: bool = False
        self._snap_info: dict = {}
        self._resizing: tuple[str, int, int] | None = None
        self._resize_orig_rect: fitz.Rect | None = None
        self._resize_rect: fitz.Rect | None = None
        self._box_overrides: dict[tuple[int, tuple[float, float]], fitz.Rect] = {}

        self._drag_origin: QPointF | None = None
        self._drag_current: QPointF | None = None
        self._ink_points: list[QPointF] = []
        self._editor: QPlainTextEdit | None = None
        self._editor_anchor: fitz.Point | None = None
        self._editor_button: QPushButton | None = None
        self._field_editor: _InlineTextEdit | None = None
        self._field_lines: list[dict] | None = None
        self._field_wrap_width: float | None = None
        self._field_start_x: float | None = None
        self._inline_kind: str | None = None
        self._field_xref: int | None = None
        self._field_line_rect: fitz.Rect | None = None
        self._field_anchor: fitz.Point | None = None
        self._field_replace_rect: fitz.Rect | None = None
        self._field_origin: tuple[float, float] | None = None
        self._field_font_size: float = DEFAULT_FONT_SIZE
        self._field_color: tuple[float, float, float] = DEFAULT_TEXT_COLOR
        self._field_font_name: str | None = None
        self._field_bold: bool = False
        self._committing: bool = False
        self._editor_opened_at: float = 0.0
        self.setMouseTracking(True)

    # ---------- 外部设置 ----------

    def set_document(self, document: PdfDocument | None, page_index: int = 0) -> None:
        self.document = document
        self.page_index = page_index
        self._close_editors()
        self.refresh()

    def set_page_index(self, index: int) -> None:
        self.page_index = index
        self._close_editors()
        self.refresh()

    def set_zoom(self, zoom: float) -> None:
        self.zoom = max(0.25, min(4.0, zoom))
        self.refresh()

    def set_tool(self, tool: str) -> None:
        self._close_editors()
        self.tool = tool
        self._hover_target = None
        self._selected = None
        self._press_pos = None
        self._press_target = None
        self._box_dragging = False
        self.setCursor(Qt.ArrowCursor if tool == TOOL_EDIT else Qt.CrossCursor)
        self._repaint()

    def set_font_size(self, size: float) -> None:
        self.font_size = max(6.0, min(72.0, size))
        if self._field_editor is not None and self._inline_kind in ("text", "free"):
            self._field_font_size = self.font_size
            font = self._field_editor.font()
            font.setPixelSize(max(8, int(round(self.font_size * self._scale))))
            self._field_editor.setFont(font)

    def set_text_color(self, color: tuple[float, float, float]) -> None:
        self.text_color = color
        if self._field_editor is not None and self._inline_kind in ("text", "free"):
            self._field_color = color

    def set_align(self, align: int) -> None:
        self._align = align

    def set_show_boxes(self, show: bool) -> None:
        self._show_boxes = show
        self._repaint()

    def _render_key(self) -> tuple:
        if self.document is None:
            return ()
        return (
            id(self.document), self.document.revision, self.page_index,
            self.zoom, self.devicePixelRatioF() or 1.0,
        )

    def refresh(self) -> None:
        self._render()
        self.resize(self.sizeHint())
        self._repaint()

    def refresh_if_needed(self) -> None:
        """文档版本号未变时跳过整页重渲染，避免编辑后重复刷新造成卡顿。"""
        if self.document is None or self.document.page_count == 0:
            return
        if self._rendered_key == self._render_key() and self._page_pixmap is not None:
            return
        self.refresh()

    def _render(self) -> None:
        key = self._render_key()
        if key and key == self._rendered_key and self._page_pixmap is not None:
            return
        self._rendered_key = key
        self._pixmap = None
        self._samples = None
        self._base_image = None
        self._base_pixmap = None
        self._page_pixmap = None
        self._widget_boxes = []
        self._fill_lines = []
        self._text_lines = []
        self._text_blocks = []
        self._hover_target = None
        if self.document is None or self.document.page_count == 0:
            return
        idx = max(0, min(self.page_index, self.document.page_count - 1))
        self.page_index = idx
        self._dpr = self.devicePixelRatioF() or 1.0
        # 逻辑像素 / PDF 点（96 DPI 对应 1.0 倍缩放），渲染时乘以 DPR 以获得
        # Windows 150% 等缩放下的原生清晰度，再用 setDevicePixelRatio 按逻辑尺寸显示。
        self._scale = self.zoom * DPI_SCALE
        self._pixmap = self.document.render_pixmap(idx, self._scale * self._dpr)
        self._samples = self._pixmap.samples
        img = QImage(
            self._samples,
            self._pixmap.width,
            self._pixmap.height,
            self._pixmap.stride,
            QImage.Format_RGB888,
        )
        # 一次性转换为 ARGB32 预乘并缓存底图 QPixmap；交互时只重绘叠加层，
        # 不再每次鼠标移动都整页复制 32MB 图像，Retina 下明显更流畅。
        self._base_image = img.convertToFormat(QImage.Format_ARGB32_Premultiplied)
        self._base_pixmap = QPixmap.fromImage(self._base_image)
        self._base_pixmap.setDevicePixelRatio(self._dpr)
        self._page_pixmap = self._base_pixmap
        self._origin = QPoint(MARGIN, MARGIN)
        # 单次解析并缓存页面布局，避免 widgets/fill_lines/text_lines/text_blocks 重复解析
        layout = self.document.page_layout(idx)
        self._widget_boxes = [
            (fitz.Rect(info["rect"]), info) for info in layout["widgets"]
        ]
        self._fill_lines = [
            (fitz.Rect(info["rect"]), info) for info in layout["fill_lines"]
        ]
        self._text_lines = layout["text_lines"]
        self._text_blocks = [
            (self._override_block_rect(idx, info), info)
            for info in layout["text_blocks"]
        ]
        if self._selected is not None:
            kind, sel_idx = self._selected
            count = {
                "widget": len(self._widget_boxes),
                "line": len(self._fill_lines),
                "text": len(self._text_blocks),
            }.get(kind, 0)
            if sel_idx >= count:
                self._selected = None
        self._compose_overlay()

    @staticmethod
    def _block_key(info: dict) -> tuple[float, float]:
        origin = info.get("origin", (0.0, 0.0))
        return (round(float(origin[0]), 1), round(float(origin[1]), 1))

    def _override_block_rect(self, page_index: int, info: dict) -> fitz.Rect:
        override = self._box_overrides.get((page_index, self._block_key(info)))
        return fitz.Rect(override) if override is not None else fitz.Rect(info["rect"])

    def _repaint(self) -> None:
        """只请求局部重绘；底图已缓存，叠加层在 paintEvent 中直接绘制。"""
        super().update()

    def _compose_overlay(self) -> None:
        """兼容旧调用：底图与叠加层已分离，无需再做整页离屏合成。"""
        return

    def sizeHint(self) -> QSize:  # noqa: N802
        if self._page_pixmap is not None:
            w = int(self._page_pixmap.width() / self._dpr)
            h = int(self._page_pixmap.height() / self._dpr)
            return QSize(w + 2 * MARGIN, h + 2 * MARGIN)
        return QSize(900, 1200)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return self.sizeHint()

    # ---------- 坐标转换 ----------

    def _event_pos(self, event) -> QPointF:
        """Qt 6 的 event.position() 已是控件逻辑坐标，与 paintEvent 完全一致。"""
        return QPointF(event.position())

    def _widget_to_pdf(self, pos: QPointF) -> fitz.Point:
        x = (pos.x() - self._origin.x()) / self._scale
        y = (pos.y() - self._origin.y()) / self._scale
        if self.document is not None:
            rect = self.document.page(self.page_index).rect
            x = max(0.0, min(x, rect.width))
            y = max(0.0, min(y, rect.height))
        return fitz.Point(x, y)

    def _pdf_to_widget(self, rect: fitz.Rect) -> QRectF:
        return QRectF(
            self._origin.x() + rect.x0 * self._scale,
            self._origin.y() + rect.y0 * self._scale,
            max(1.0, rect.width * self._scale),
            max(1.0, rect.height * self._scale),
        )

    def _visible_canvas_rect(self) -> QRect:
        """当前滚动视口在画布坐标系中的可见区域。"""
        parent = self.parentWidget()
        while parent is not None and not isinstance(parent, QScrollArea):
            parent = parent.parentWidget()
        if isinstance(parent, QScrollArea):
            top_left = self.mapFromGlobal(parent.viewport().mapToGlobal(QPoint(0, 0)))
            return QRect(top_left, parent.viewport().size())
        return QRect(QPoint(0, 0), self.size())

    def _drag_rect_pdf(self) -> fitz.Rect | None:
        if self._drag_origin is None or self._drag_current is None:
            return None
        p1 = self._widget_to_pdf(self._drag_origin)
        p2 = self._widget_to_pdf(self._drag_current)
        return fitz.Rect(min(p1.x, p2.x), min(p1.y, p2.y), max(p1.x, p2.x), max(p1.y, p2.y))

    def _handle_at(self, pos: QPointF) -> int | None:
        """若鼠标落在当前选中框的 8 个控制点上，返回控制点序号。"""
        if self._selected is None:
            return None
        kind, index = self._selected
        rects = {
            "text": self._text_blocks,
            "widget": self._widget_boxes,
            "line": self._fill_lines,
        }
        group = rects.get(kind, [])
        if index >= len(group):
            return None
        box = self._pdf_to_widget(group[index][0])
        tol = 5.5
        for i, pt in enumerate(self._handle_points(box)):
            if (pos - pt).manhattanLength() > tol:
                continue
            # 细长框的中心与上下/左右中点控制点很近：点框内必须是编辑而非缩放
            if i in (1, 5) and box.height() < 2 * tol and abs(pos.y() - box.center().y()) < 4:
                continue
            if i in (3, 7) and box.width() < 2 * tol and abs(pos.x() - box.center().x()) < 4:
                continue
            return i
        return None

    @staticmethod
    def _compute_resize_rect(
        orig: fitz.Rect, handle: int, dx: float, dy: float
    ) -> fitz.Rect:
        """按拖动的控制点调整编辑框尺寸，保持最小可编辑尺寸。"""
        r = fitz.Rect(orig)
        if handle in (0, 6, 7):
            r.x0 = min(r.x1 - 18, r.x0 + dx)
        if handle in (2, 3, 4):
            r.x1 = max(r.x0 + 18, r.x1 + dx)
        if handle in (0, 1, 2):
            r.y0 = min(r.y1 - 7, r.y0 + dy)
        if handle in (4, 5, 6):
            r.y1 = max(r.y0 + 7, r.y1 + dy)
        return r

    def _hit_target(self, pos: QPointF) -> tuple[str, int] | None:
        point = self._widget_to_pdf(pos)
        if self.document is None:
            return None
        page_rect = self.document.page(self.page_index).rect
        if not page_rect.contains(point):
            return None

        for index, (rect, _info) in enumerate(self._widget_boxes):
            if rect.contains(point):
                return ("widget", index)
        for index, (rect, _info) in enumerate(self._fill_lines):
            box = fitz.Rect(rect.x0 - 2, rect.y0 - 16, rect.x1 + 2, rect.y0 + 4)
            if box.contains(point):
                return ("line", index)
        if self.tool == TOOL_EDIT:
            matches: list[tuple[float, int]] = []
            for index, (rect, _info) in enumerate(self._text_blocks):
                padded = fitz.Rect(
                    rect.x0 - HIT_PAD_X, rect.y0 - HIT_PAD_Y,
                    rect.x1 + HIT_PAD_X, rect.y1 + HIT_PAD_Y,
                )
                if padded.contains(point):
                    center = fitz.Point((rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2)
                    matches.append((abs(point.x - center.x) + abs(point.y - center.y), index))
            if matches:
                matches.sort(key=lambda item: item[0])
                return ("text", matches[0][1])
        return None

    # ---------- 绘制 ----------

    @staticmethod
    def _handle_points(box: QRectF) -> list[QPointF]:
        """选中编辑框四周 8 个控制点（左上、上中、右上、右中、右下、下中、左下、左中）。"""
        return [
            QPointF(box.left(), box.top()),
            QPointF((box.left() + box.right()) / 2, box.top()),
            QPointF(box.right(), box.top()),
            QPointF(box.right(), (box.top() + box.bottom()) / 2),
            QPointF(box.right(), box.bottom()),
            QPointF((box.left() + box.right()) / 2, box.bottom()),
            QPointF(box.left(), box.bottom()),
            QPointF(box.left(), (box.top() + box.bottom()) / 2),
        ]

    @classmethod
    def _draw_handles(cls, painter: QPainter, box: QRectF, color: QColor | None = None) -> None:
        """在选中编辑框四周绘制 8 个可拖动调整大小的控制点（仿 Acrobat）。

        必须保存/恢复画刷：控制点使用白色实心填充，若污染 painter 状态，
        之后所有只描边的 drawRect 都会把编辑框整块填白，导致其他编辑栏文字消失。
        """
        painter.save()
        pen = QPen(color or ACCENT, 1.2)
        brush = QColor(255, 255, 255)
        painter.setPen(pen)
        painter.setBrush(brush)
        r = 3.0 if IS_MACOS else 2.6
        for pt in cls._handle_points(box):
            painter.drawEllipse(pt, r, r)
        painter.restore()

    @staticmethod
    def _draw_marker(painter: QPainter, x: float, y: float, size: float = 3.5) -> None:
        """Acrobat 对齐参考线端点的小菱形标记。"""
        painter.save()
        painter.setBrush(GUIDE_COLOR)
        painter.setPen(QPen(GUIDE_COLOR.darker(120), 0.8))
        painter.drawPolygon(
            QPolygonF(
                [
                    QPointF(x, y - size),
                    QPointF(x + size, y),
                    QPointF(x, y + size),
                    QPointF(x - size, y),
                ]
            )
        )
        painter.restore()

    def _draw_spacing_bar(
        self, painter: QPainter, axis: str, start: float, end: float,
        at: float, value: float,
    ) -> None:
        """Acrobat 式绿色双箭头间距标注（含数值）。"""
        painter.save()
        color = QColor(GUIDE_COLOR.red(), GUIDE_COLOR.green(), GUIDE_COLOR.blue(), 220)
        painter.setPen(QPen(color, 1.0))
        painter.setBrush(color)
        if axis == "h":
            y = at
            painter.drawLine(QPointF(start, y), QPointF(end, y))
            painter.drawPolygon(QPolygonF([QPointF(start, y), QPointF(start + 5, y - 2.5), QPointF(start + 5, y + 2.5)]))
            painter.drawPolygon(QPolygonF([QPointF(end, y), QPointF(end - 5, y - 2.5), QPointF(end - 5, y + 2.5)]))
            label = f"{value:.1f}"
            tx, ty = (start + end) / 2, y - 3
        else:
            x = at
            painter.drawLine(QPointF(x, start), QPointF(x, end))
            painter.drawPolygon(QPolygonF([QPointF(x, start), QPointF(x - 2.5, start + 5), QPointF(x + 2.5, start + 5)]))
            painter.drawPolygon(QPolygonF([QPointF(x, end), QPointF(x - 2.5, end - 5), QPointF(x + 2.5, end - 5)]))
            label = f"{value:.1f}"
            tx, ty = x + 5, (start + end) / 2
        painter.setBrush(Qt.NoBrush)
        metrics = painter.fontMetrics()
        tw, th = metrics.horizontalAdvance(label) + 4, metrics.height()
        painter.fillRect(QRectF(tx - 2, ty - th, tw, th), QColor(255, 255, 255, 225))
        painter.setPen(QPen(GUIDE_COLOR.darker(130), 1.0))
        painter.drawText(QPointF(tx, ty - 2), label)
        painter.restore()

    def _draw_smart_guides(
        self, painter: QPainter, moved: fitz.Rect, snap_info: dict,
    ) -> None:
        """绘制 Adobe 风格智能对齐：贯穿参考线 + 端点菱形 + 与邻近框的间距标注。"""
        if self.document is None:
            return
        page = self.document.page(self.page_index)
        px0, py0 = self._origin.x(), self._origin.y()
        px1, py1 = px0 + page.rect.width * self._scale, py0 + page.rect.height * self._scale
        box = self._pdf_to_widget(moved)
        guide = QColor(GUIDE_COLOR.red(), GUIDE_COLOR.green(), GUIDE_COLOR.blue(), 225)
        painter.setPen(QPen(guide, 1.0, Qt.SolidLine))
        for line in snap_info.get("lines", []):
            axis, pos, other = line
            if axis == "v":
                x = px0 + pos * self._scale
                painter.drawLine(QPointF(x, py0), QPointF(x, py1))
                self._draw_marker(painter, x, box.top())
                self._draw_marker(painter, x, box.bottom())
                if other is not None:
                    ob = self._pdf_to_widget(other)
                    self._draw_marker(painter, x, ob.top())
                    self._draw_marker(painter, x, ob.bottom())
            else:
                y = py0 + pos * self._scale
                painter.drawLine(QPointF(px0, y), QPointF(px1, y))
                self._draw_marker(painter, box.left(), y)
                self._draw_marker(painter, box.right(), y)
                if other is not None:
                    ob = self._pdf_to_widget(other)
                    self._draw_marker(painter, ob.left(), y)
                    self._draw_marker(painter, ob.right(), y)
        for spacing in snap_info.get("spacings", []):
            self._draw_spacing_bar(painter, *spacing)

    def _draw_outline(
        self, painter: QPainter, box: QRectF, *, hovered: bool, selected: bool,
        idle_alpha: int = 0, radius: float = 0.0,
    ) -> None:
        """macOS 圆角柔和描边；所有控制点绘制均 save/restore，避免画刷污染。"""
        painter.setBrush(Qt.NoBrush)
        if selected or hovered:
            painter.fillRect(box, QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), 30 if selected else 20))
            painter.setPen(QPen(ACCENT, 1.7 if selected else 1.4))
        else:
            if idle_alpha:
                painter.fillRect(box, QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), idle_alpha))
            painter.setPen(QPen(FIELD_BORDER, 1.0))
        if radius > 0:
            painter.drawRoundedRect(box, radius, radius)
        else:
            painter.drawRect(box)
        if selected:
            self._draw_handles(painter, box)

    def _paint_overlays(self, painter: QPainter, visible: QRect) -> None:
        """绘制可交互框线与参考线（使用 Qt 逻辑坐标，由系统自动按 DPR 缩放）。"""
        # 任何控制点/间距标注都必须 save/restore 画刷，
        # 否则白色实心画刷会污染后续 drawRect，使其他编辑栏的文字被整块填白。
        painter.setBrush(Qt.NoBrush)
        radius = 4.0 if IS_MACOS else 0.0

        # 表单字段与下划线填空位：极淡的提示轮廓，悬停/选中时再突出
        if self.tool in (TOOL_EDIT, TOOL_TEXT):
            for index, (rect, _info) in enumerate(self._widget_boxes):
                box = self._pdf_to_widget(rect)
                if not box.intersects(visible):
                    continue
                self._draw_outline(
                    painter, box,
                    hovered=self._hover_target == ("widget", index),
                    selected=self._selected == ("widget", index) and not self._box_dragging,
                    idle_alpha=14,
                    radius=radius,
                )
            for index, (rect, _info) in enumerate(self._fill_lines):
                box = self._pdf_to_widget(
                    fitz.Rect(rect.x0 - 2, rect.y0 - 16, rect.x1 + 2, rect.y0 + 4)
                )
                if not box.intersects(visible):
                    continue
                self._draw_outline(
                    painter, box,
                    hovered=self._hover_target == ("line", index),
                    selected=self._selected == ("line", index) and not self._box_dragging,
                    idle_alpha=12,
                    radius=radius,
                )

        # 文字块：默认仅在悬停/选中时显示，避免整页布满杂乱框线；
        # 可在「视图 → 显示所有文本框外框」中开启常驻外框。
        if self.tool == TOOL_EDIT:
            for index, (rect, _info) in enumerate(self._text_blocks):
                hovered = self._hover_target == ("text", index)
                selected = self._selected == ("text", index)
                if self._box_dragging and selected:
                    continue
                if not (self._show_boxes or hovered or selected):
                    continue
                box = self._pdf_to_widget(rect)
                if not box.intersects(visible):
                    continue
                painter.setBrush(Qt.NoBrush)
                if selected:
                    painter.fillRect(box, QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), 22))
                    painter.setPen(QPen(ACCENT, 1.8))
                elif hovered:
                    painter.setPen(QPen(ACCENT_HOVER, 1.4))
                else:
                    painter.setPen(QPen(IDLE_BORDER, 0.8))
                if radius > 0:
                    painter.drawRoundedRect(box, 3.0, 3.0)
                else:
                    painter.drawRect(box)
                if selected:
                    self._draw_handles(painter, box)

        # 拖拽编辑框：智能对齐参考线 + 吸附间距标注
        if self._box_dragging and (self._press_target or self._selected) is not None:
            kind, index = self._press_target or self._selected
            rects = {
                "text": self._text_blocks,
                "widget": self._widget_boxes,
                "line": self._fill_lines,
            }
            if index < len(rects.get(kind, [])):
                src_rect = rects[kind][index][0]
                dx, dy = self._drag_delta
                moved = fitz.Rect(
                    src_rect.x0 + dx, src_rect.y0 + dy,
                    src_rect.x1 + dx, src_rect.y1 + dy,
                )
                self._draw_smart_guides(painter, moved, self._snap_info)
                box = self._pdf_to_widget(moved)
                guide_color = GUIDE_COLOR if self._shift_align else ACCENT
                painter.setBrush(Qt.NoBrush)
                painter.fillRect(box, QColor(GUIDE_COLOR.red(), GUIDE_COLOR.green(), GUIDE_COLOR.blue(), 28)
                                 if self._shift_align else QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), 36))
                painter.setPen(QPen(guide_color, 1.7, Qt.SolidLine))
                if radius > 0:
                    painter.drawRoundedRect(box, radius, radius)
                else:
                    painter.drawRect(box)
                self._draw_handles(painter, box, guide_color)

        if self._resizing is not None and self._resize_rect is not None:
            box = self._pdf_to_widget(self._resize_rect)
            painter.setBrush(Qt.NoBrush)
            painter.fillRect(box, QColor(GUIDE_COLOR.red(), GUIDE_COLOR.green(), GUIDE_COLOR.blue(), 26))
            painter.setPen(QPen(GUIDE_COLOR, 1.7, Qt.SolidLine))
            if radius > 0:
                painter.drawRoundedRect(box, radius, radius)
            else:
                painter.drawRect(box)
            self._draw_handles(painter, box, GUIDE_COLOR)

        if self._drag_origin is not None and self._drag_current is not None:
            painter.setBrush(Qt.NoBrush)
            rect = QRectF(self._drag_origin, self._drag_current).normalized()
            if self.tool == TOOL_HIGHLIGHT:
                painter.setPen(QPen(QColor(220, 170, 0), 2, Qt.DashLine))
                painter.setBrush(QColor(255, 235, 100, 80))
            else:
                painter.setPen(QPen(ACCENT, 2, Qt.DashLine))
                painter.setBrush(QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), 30))
            painter.drawRect(rect)

        if len(self._ink_points) >= 2:
            painter.setPen(QPen(QColor(217, 31, 31), 2.5, Qt.SolidLine, Qt.RoundCap))
            painter.drawPolyline(QPolygonF(self._ink_points))

    def paintEvent(self, event) -> None:  # noqa: N802
        """先贴缓存底图，再在独立 painter 状态中绘制编辑框叠加层。"""
        painter = QPainter(self)
        if self._base_pixmap is not None:
            x, y = self._origin.x(), self._origin.y()
            w = int(self._base_pixmap.width() / self._dpr)
            h = int(self._base_pixmap.height() / self._dpr)
            painter.drawPixmap(QPoint(x, y), self._base_pixmap)
            painter.setPen(QPen(QColor(0, 0, 0, 28) if IS_MACOS else QColor(0, 0, 0, 55), 1))
            painter.drawRect(QRect(x, y, w, h))
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing, True)
            # Qt 6 的 QWidget painter 已自动按设备像素比缩放逻辑坐标；
            # 此处不可再乘 _dpr 或平移 -origin，否则 Retina 下叠加层会放大
            # 2 倍并偏移到页面之外（框线与文字错位、页面布满杂乱框）。
            if self.document is not None and self.document.page_count:
                page = self.document.page(self.page_index).rect
                painter.setClipRect(self._pdf_to_widget(page))
            self._paint_overlays(painter, self.rect())
            painter.restore()

    # ---------- 内联文字编辑 ----------

    def _open_editor(self, pos: QPointF) -> None:
        self._close_editors()
        if self.document is None:
            return
        self._editor_anchor = self._widget_to_pdf(pos)
        editor = QPlainTextEdit(self)
        editor.setObjectName("pageEditor")
        editor.setPlaceholderText("输入文字…  Enter 插入，Esc 取消")
        editor.setMaximumHeight(140)
        editor.resize(300, 84)
        button = QPushButton("插入文字", self)
        button.setObjectName("primary")
        button.resize(96, 30)

        visible = self._visible_canvas_rect()
        x = max(self._origin.x(), min(int(pos.x()), visible.right() - 310))
        y = max(self._origin.y(), min(int(pos.y()), visible.bottom() - 130))
        editor.move(max(0, x), max(0, y))
        button.move(max(0, x), max(0, y) + editor.height() + 4)
        button.clicked.connect(self._commit_editor)
        editor.installEventFilter(self)
        self._editor = editor
        self._editor_button = button
        editor.raise_()
        editor.show()
        self._animate_editor_appear(editor)
        button.raise_()
        button.show()
        editor.setFocus()

    @staticmethod
    def _animate_editor_appear(widget: QWidget) -> None:
        """内联编辑器淡入过渡，动画结束后移除效果避免影响输入性能。"""
        effect = QGraphicsOpacityEffect(widget)
        effect.setOpacity(0.0)
        widget.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b"opacity", widget)
        anim.setDuration(140)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.finished.connect(lambda: widget.setGraphicsEffect(None))
        anim.start()

    def _open_inline_edit(
        self,
        kind: str,
        box: QRectF,
        placeholder: str,
        value: str = "",
        xref: int | None = None,
        line_rect: fitz.Rect | None = None,
        replace_rect: fitz.Rect | None = None,
        anchor: fitz.Point | None = None,
        origin: tuple[float, float] | None = None,
        font_size: float | None = None,
        color: tuple[float, float, float] | None = None,
        font_name: str | None = None,
        bold: bool = False,
        lines: list[dict] | None = None,
        wrap_width: float | None = None,
    ) -> None:
        self._close_editors()
        visible = self._visible_canvas_rect()
        pad = 4
        width = max(box.width() + pad * 2, 120)
        eff_size = self.font_size if font_size is None else font_size
        font_px = max(8, int(round(eff_size * self._scale)))
        line_h = max(14, int(font_px * 1.35))
        height = max(box.height() + pad * 2, line_h * max(1, len(value.splitlines())) + 8, 27)
        x = max(0, min(box.x() - pad, visible.right() - width - 4))
        y = max(visible.top(), min(box.y() - pad, visible.bottom() - height - 4))
        editor = _InlineTextEdit(self)
        editor.setObjectName("widgetEditor")
        editor.setPlaceholderText(placeholder)
        editor.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        editor.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        editor.setMaximumHeight(240)
        editor.setText(value)
        option = editor.document().defaultTextOption()
        option.setAlignment(
            Qt.AlignRight if self._align == 2 else Qt.AlignHCenter if self._align == 1 else Qt.AlignLeft
        )
        editor.document().setDefaultTextOption(option)
        font = self.font()
        # 按页面实际渲染像素设置字号，让输入框与 PDF 原文大小完全一致
        font.setPixelSize(font_px)
        editor.setFont(font)
        editor.setGeometry(QRect(int(x), int(y), int(width), int(height)))
        editor.textChanged.connect(lambda: self._sync_editor_height(editor, visible))
        self._sync_editor_height(editor, visible)
        editor.installEventFilter(self)
        self._field_editor = editor
        self._inline_kind = kind
        self._field_xref = xref
        self._field_line_rect = line_rect
        self._field_replace_rect = replace_rect
        self._field_anchor = anchor
        self._field_origin = origin
        self._field_lines = lines
        self._field_wrap_width = wrap_width
        self._field_font_size = eff_size
        self._field_color = self.text_color if color is None else color
        self._field_font_name = font_name
        self._field_bold = bold
        editor.raise_()
        editor.show()
        self._animate_editor_appear(editor)
        editor.setFocus()
        if value:
            editor.selectAll()
        self._editor_opened_at = time.monotonic()

    def _sync_editor_height(self, editor: QPlainTextEdit, visible: QRect) -> None:
        """按实际换行后的文档高度自动伸展内联编辑框，避免长文本被裁切。"""
        if editor is not self._field_editor or self._field_editor is None:
            return
        content_h = int(editor.document().documentLayout().documentSize().height())
        needed = max(27, min(240, content_h + 14))
        if abs(editor.height() - needed) <= 2:
            return
        g = editor.geometry()
        top = max(visible.top(), g.top() - (needed - g.height()))
        editor.setGeometry(QRect(g.left(), int(top), g.width(), needed))

    def eventFilter(self, obj, event) -> bool:
        if obj is self._editor and event.type() == QEvent.KeyPress:
            key = event.key()
            if key == Qt.Key_Escape:
                self._close_editors()
                return True
            if key == Qt.Key_Return and not (event.modifiers() & Qt.ShiftModifier):
                self._commit_editor()
                return True
        if obj is self._field_editor:
            if event.type() == QEvent.FocusOut:
                self._on_editing_finished()
            elif event.type() == QEvent.KeyPress:
                key = event.key()
                if key == Qt.Key_Escape:
                    self._close_editors()
                    return True
                if key in (Qt.Key_Return, Qt.Key_Enter) and (
                    event.modifiers() & Qt.ControlModifier
                ):
                    self._commit_field_editor()
                    return True
        return super().eventFilter(obj, event)

    def _commit_editor(self) -> None:
        if self._editor is None or self.document is None or self._editor_anchor is None:
            return
        text = self._editor.toPlainText().strip()
        anchor = self._editor_anchor
        self._close_editors()
        if not text:
            return
        ok = self.document.add_text(
            self.page_index, anchor.x, anchor.y, text, self.font_size, self.text_color
        )
        if ok:
            self.edited.emit("添加文字")
        else:
            self.edited.emit("文字超出页面范围，请换一个位置或减小字号")

    def _on_editing_finished(self) -> None:
        """忽略编辑框刚创建时 Qt 发出的伪 FocusOut/editingFinished，防止误关输入框。"""
        if time.monotonic() - self._editor_opened_at < 0.20:
            return
        self._commit_field_editor()

    def _commit_field_editor(self) -> None:
        if self._committing or self._field_editor is None or self.document is None:
            return
        self._committing = True
        value = self._field_editor.text()
        kind = self._inline_kind
        xref = self._field_xref
        line_rect = self._field_line_rect
        replace_rect = self._field_replace_rect or line_rect
        anchor = self._field_anchor
        origin = self._field_origin
        font_size = self._field_font_size
        color = self._field_color
        font_name = self._field_font_name
        bold = self._field_bold
        lines = self._field_lines
        wrap_width = self._field_wrap_width
        start_x = self._field_start_x
        self._close_editors()
        self._committing = False
        if kind == "widget" and xref is not None:
            self.document.fill_widget(
                self.page_index, xref, " ".join(value.splitlines())
            )
            self.edited.emit("填写表单字段")
        elif kind == "text" and lines:
            # 允许空字符串清空内容；按编辑框宽度/单元格宽度自动换行
            self.document.replace_text_block(
                self.page_index, lines, value,
                wrap_width=wrap_width,
                start_x=start_x,
                font_name=font_name, bold=bold,
            )
            self.edited.emit("修改文字")
        elif kind == "line" and line_rect is not None:
            single = " ".join(value.splitlines()).strip()
            existing = self._existing_text_in_rect(replace_rect)
            if existing is not None:
                # 下划线填空位已有文字（如「和诶嘿」）：沿用原字体/字号/颜色原位替换，
                # 输入为空时直接擦除，使内容可以真正变成空白
                self.document.replace_text_line(
                    self.page_index, fitz.Rect(existing["bbox"]), existing["origin"],
                    single, existing["font_size"], existing["color"], 0,
                    font_name=existing["font_name"], bold=existing["bold"],
                )
                self.edited.emit("修改横线内容" if single else "清空横线内容")
            elif single:
                y = line_rect.y0 - font_size * 1.15
                ok = self.document.add_text(
                    self.page_index, line_rect.x0 + 2, y, single,
                    font_size, color,
                )
                self.edited.emit("填写横线内容" if ok else "文字超出页面范围")
        elif " ".join(value.splitlines()).strip() and kind == "free" and anchor is not None:
            y = anchor.y - font_size * 1.15
            ok = self.document.add_text(
                self.page_index, anchor.x, y, " ".join(value.splitlines()).strip(),
                font_size, color,
            )
            self.edited.emit("添加文字" if ok else "文字超出页面范围")

    def _close_editors(self) -> None:
        if self._editor is not None:
            self._editor.removeEventFilter(self)
            self._editor.hide()
            self._editor.deleteLater()
            self._editor = None
        if self._editor_button is not None:
            self._editor_button.hide()
            self._editor_button.deleteLater()
            self._editor_button = None
        self._editor_anchor = None
        if self._field_editor is not None:
            self._field_editor.removeEventFilter(self)
            self._field_editor.hide()
            self._field_editor.deleteLater()
            self._field_editor = None
        self._inline_kind = None
        self._field_xref = None
        self._field_line_rect = None
        self._field_replace_rect = None
        self._field_anchor = None
        self._field_origin = None
        self._field_lines = None
        self._field_wrap_width = None
        self._field_start_x = None
        self._field_font_name = None
        self._field_bold = False

    # ---------- 点击编辑 ----------

    def _existing_text_in_rect(self, rect: fitz.Rect) -> dict | None:
        """寻找位于指定矩形内的已有文字行，用于编辑时继承原字体样式。"""
        if self.document is None:
            return None
        probe = fitz.Rect(rect.x0 + 1, rect.y0, rect.x1 - 1, rect.y1)
        candidates = []
        for line in self.document.text_lines(self.page_index):
            bbox = fitz.Rect(line["bbox"])
            if bbox.intersects(probe):
                overlap = (bbox & probe).get_area()
                candidates.append((overlap, line))
        if not candidates:
            return None
        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][1]

    def _open_text_box_editor(self, target: tuple[str, int], pos: QPointF | None = None) -> None:
        """打开 Adobe 式文字编辑框：按点击位置命中块内具体一行。"""
        if self.document is None or target[0] != "text":
            return
        index = target[1]
        if index >= len(self._text_blocks):
            return
        rect, info = self._text_blocks[index]
        lines = info["lines"]
        anchor_line = lines[0]
        if pos is not None:
            point = self._widget_to_pdf(pos)
            best = None
            for line in lines:
                bbox = fitz.Rect(line["rect"])
                padded = fitz.Rect(
                    bbox.x0 - 1, bbox.y0 - 2, bbox.x1 + 1, bbox.y1 + 2
                )
                if padded.contains(point):
                    anchor_line = line
                    break
                dist = abs(point.y - (bbox.y0 + bbox.y1) / 2)
                if best is None or dist < best[0]:
                    best = (dist, line)
            else:
                anchor_line = best[1]
        override = self._box_overrides.get((self.page_index, self._block_key(info)))
        cell = self.document.cell_for_rect(self.page_index, rect)
        natural_width = max(20.0, rect.width + 8)
        if override is not None:
            box_pdf = fitz.Rect(override)
            start_x = box_pdf.x0 + 2
            wrap_width = max(20.0, box_pdf.width - 4)
        elif cell is not None:
            start_x = max(cell.x0 + 2, anchor_line["origin"][0])
            # 长文本必须限制在当前表格单元格可用宽度内，不能溢出到相邻列
            wrap_width = max(20.0, min(cell.x1 - 2 - start_x, natural_width))
        else:
            start_x = anchor_line["origin"][0]
            wrap_width = natural_width
        # 拖动/缩放后编辑框可能贴近单元格右边界，剩余宽度不足以容纳原行；
        # 此时按编辑框自身宽度换行，避免把正在修改的文字强行折成极窄一列而截断。
        min_width = max(36.0, natural_width - 6)
        if cell is not None and wrap_width < min_width:
            fallback = max(20.0, fitz.Rect(override).width - 4) if override is not None else natural_width
            wrap_width = max(wrap_width, fallback)
        # 编辑框需覆盖整行文字的实际像素宽度，否则右侧会露出原 PDF 的半个字/表格线
        full_text = "\n".join(l["text"] for l in lines)
        line_rects = [fitz.Rect(l["rect"]) for l in lines]
        text_bbox = fitz.Rect(
            min(r.x0 for r in line_rects),
            min(r.y0 for r in line_rects),
            max(r.x1 for r in line_rects),
            max(r.y1 for r in line_rects),
        )
        page_w = self.document.page(self.page_index).rect.width
        editor_rect = fitz.Rect(
            rect.x0 - 2,
            rect.y0 - 2,
            min(page_w - 2, max(rect.x1 + 2, text_bbox.x1 + 4)),
            rect.y1 + 2,
        )
        self._open_inline_edit(
            "text",
            self._pdf_to_widget(editor_rect),
            "修改文字…（Enter 换行，Esc 取消）",
            full_text,
            line_rect=fitz.Rect(info["rect"]),
            origin=anchor_line["origin"],
            font_size=anchor_line["font_size"],
            color=anchor_line["color"],
            font_name=anchor_line.get("font_name"),
            bold=anchor_line.get("bold", False),
            lines=lines,
            wrap_width=wrap_width,
        )
        self._field_start_x = start_x

    def _edit_at(self, pos: QPointF) -> None:
        """编辑模式：根据命中目标打开对应编辑框，空白处不弹框。"""
        if self.document is None:
            return
        target = self._hit_target(pos)
        if target is None:
            return

        kind, index = target
        if kind == "widget":
            rect, info = self._widget_boxes[index]
            if info["type"] == "CheckBox":
                current = str(info["value"]).lower() in ("true", "1", "yes", "是")
                self.document.fill_widget(self.page_index, info["xref"], not current)
                self.edited.emit("切换复选框")
                self.refresh()
            else:
                self._open_inline_edit(
                    "widget",
                    self._pdf_to_widget(rect),
                    info["name"] or "输入内容",
                    str(info["value"] or ""),
                    xref=info["xref"],
                )
        elif kind == "line":
            rect, info = self._fill_lines[index]
            box = self._pdf_to_widget(
                fitz.Rect(rect.x0 - 2, rect.y0 - 16, rect.x1 + 2, rect.y0 + 4)
            )
            probe = fitz.Rect(rect.x0 - 2, rect.y0 - 16, rect.x1 + 2, rect.y0 + 4)
            existing = self._existing_text_in_rect(probe)
            if existing is not None:
                self._open_inline_edit(
                    "line", box, info["label"] + " 输入内容",
                    existing["text"], line_rect=rect, replace_rect=probe,
                    font_size=existing["font_size"],
                    color=existing["color"],
                    font_name=existing["font_name"],
                    bold=existing["bold"],
                )
            else:
                self._open_inline_edit(
                    "line", box, info["label"] + " 输入内容",
                    line_rect=rect, replace_rect=probe, font_size=self.font_size,
                )
        else:
            self._open_text_box_editor(target, pos)

    # ---------- 智能对齐吸附 ----------

    def _compute_snap(
        self, src_rect: fitz.Rect, dx: float, dy: float, shift: bool
    ) -> tuple[float, float, dict]:
        """按其他编辑框的边缘/中心吸附，并生成 Acrobat 式参考线与间距标注。"""
        snap: dict = {"lines": [], "spacings": []}
        if self.document is None:
            return dx, dy, snap
        moving = fitz.Rect(
            src_rect.x0 + dx, src_rect.y0 + dy,
            src_rect.x1 + dx, src_rect.y1 + dy,
        )
        others: list[fitz.Rect] = []
        for group in (self._text_blocks, self._widget_boxes, self._fill_lines):
            for rect, _info in group:
                if abs(rect.x0 - src_rect.x0) < 0.5 and abs(rect.y0 - src_rect.y0) < 0.5:
                    continue
                others.append(rect)
        threshold = max(2.5, 7.0 / self._scale)
        lock_x = shift and abs(dx) < abs(dy)
        lock_y = shift and abs(dx) >= abs(dy)

        mx = (moving.x0, (moving.x0 + moving.x1) / 2, moving.x1)
        my = (moving.y0, (moving.y0 + moving.y1) / 2, moving.y1)
        best_x: tuple[float, float, float, fitz.Rect | None] | None = None
        best_y: tuple[float, float, float, fitz.Rect | None] | None = None
        for rect in others:
            ox = (rect.x0, (rect.x0 + rect.x1) / 2, rect.x1)
            oy = (rect.y0, (rect.y0 + rect.y1) / 2, rect.y1)
            for a in mx:
                for b in ox:
                    delta = b - a
                    if abs(delta) <= threshold and (best_x is None or abs(delta) < best_x[0]):
                        best_x = (abs(delta), delta, b, rect)
            for a in my:
                for b in oy:
                    delta = b - a
                    if abs(delta) <= threshold and (best_y is None or abs(delta) < best_y[0]):
                        best_y = (abs(delta), delta, b, rect)
        if best_x is not None:
            if not lock_x:
                dx += best_x[1]
                moving += (best_x[1], 0, best_x[1], 0)
            snap["lines"].append(("v", best_x[2], best_x[3]))
        if best_y is not None:
            if not lock_y:
                dy += best_y[1]
                moving += (0, best_y[1], 0, best_y[1])
            snap["lines"].append(("h", best_y[2], best_y[3]))

        # 邻近框间距标注：水平方向取最近左右邻居，竖直方向取最近上下邻居
        left = right = None
        above = below = None
        for rect in others:
            y_overlap = min(moving.y1, rect.y1) - max(moving.y0, rect.y0)
            x_overlap = min(moving.x1, rect.x1) - max(moving.x0, rect.x0)
            if y_overlap > 0.25 * min(moving.height, rect.height):
                if rect.x1 <= moving.x0 + 0.5 and moving.x0 - rect.x1 <= 90:
                    gap = moving.x0 - rect.x1
                    if left is None or gap < left[0]:
                        left = (gap, rect.x1)
                if rect.x0 >= moving.x1 - 0.5 and rect.x0 - moving.x1 <= 90:
                    gap = rect.x0 - moving.x1
                    if right is None or gap < right[0]:
                        right = (gap, rect.x0)
            if x_overlap > 0.25 * min(moving.width, rect.width):
                if rect.y1 <= moving.y0 + 0.5 and moving.y0 - rect.y1 <= 45:
                    gap = moving.y0 - rect.y1
                    if above is None or gap < above[0]:
                        above = (gap, rect.y1)
                if rect.y0 >= moving.y1 - 0.5 and rect.y0 - moving.y1 <= 45:
                    gap = rect.y0 - moving.y1
                    if below is None or gap < below[0]:
                        below = (gap, rect.y0)
        bar_y = moving.y0 - 3.0
        if left is not None:
            snap["spacings"].append(("h", left[1], moving.x0, bar_y, left[0]))
        if right is not None:
            snap["spacings"].append(("h", moving.x1, right[1], bar_y, right[0]))
        bar_x = moving.x0 - 3.0
        if above is not None:
            snap["spacings"].append(("v", above[1], moving.y0, bar_x, above[0]))
        if below is not None:
            snap["spacings"].append(("v", moving.y1, below[1], bar_x, below[0]))
        return dx, dy, snap

    def _update_drag_delta(self, shift: bool) -> None:
        """按 Shift 轴向锁定 + 智能吸附更新当前拖拽偏移。"""
        target = self._press_target or self._selected
        if target is None or self._drag_start_pdf is None:
            return
        kind, index = target
        rects = {
            "text": self._text_blocks,
            "widget": self._widget_boxes,
            "line": self._fill_lines,
        }
        if index >= len(rects.get(kind, [])):
            return
        src_rect = rects[kind][index][0]
        dx, dy = self._raw_drag_delta
        if shift:
            if abs(dx) >= abs(dy):
                dy = 0.0
            else:
                dx = 0.0
        dx, dy, snap = self._compute_snap(src_rect, dx, dy, shift)
        self._drag_delta = (dx, dy)
        self._snap_info = snap
        self._shift_align = shift or bool(snap["lines"])

    # ---------- 鼠标事件 ----------

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if self._box_dragging and event.key() in (Qt.Key_Shift, Qt.Key_Control):
            self._update_drag_delta(bool(event.modifiers() & Qt.ShiftModifier))
            self._repaint()
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:  # noqa: N802
        if self._box_dragging and event.key() in (Qt.Key_Shift, Qt.Key_Control):
            self._update_drag_delta(bool(event.modifiers() & Qt.ShiftModifier))
            self._repaint()
        super().keyReleaseEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self.document is None or event.button() != Qt.LeftButton:
            return
        pos = self._event_pos(event)
        if self._field_editor is not None:
            self._commit_field_editor()
        elif self._editor is not None:
            self._commit_editor()
        if self.tool == TOOL_EDIT:
            handle = self._handle_at(pos)
            if handle is not None and self._selected is not None:
                kind, index = self._selected
                group = {
                    "text": self._text_blocks,
                    "widget": self._widget_boxes,
                    "line": self._fill_lines,
                }.get(kind, [])
                if index < len(group):
                    self._resizing = (kind, index, handle)
                    self._resize_orig_rect = fitz.Rect(group[index][0])
                    self._resize_rect = fitz.Rect(self._resize_orig_rect)
                    self._press_pos = pos
                    self._press_target = self._selected
                    self._drag_start_pdf = self._widget_to_pdf(pos)
                    self._repaint()
                    return
            target = self._hit_target(pos)
            self._press_pos = pos
            self._press_target = target
            self._box_dragging = False
            self._drag_start_pdf = self._widget_to_pdf(pos)
            self._raw_drag_delta = (0.0, 0.0)
            self._drag_delta = (0.0, 0.0)
            self._snap_info = {}
            self._shift_align = bool(event.modifiers() & Qt.ShiftModifier)
            if target is None:
                self._selected = None
                self._repaint()
        elif self.tool == TOOL_TEXT:
            self._open_editor(pos)
        elif self.tool in (TOOL_HIGHLIGHT, TOOL_REPLACE):
            self._drag_origin = pos
            self._drag_current = pos
        elif self.tool == TOOL_INK:
            self._ink_points = [pos]
            self._repaint()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        pos = self._event_pos(event)
        if self._resizing is not None and self._drag_start_pdf is not None:
            now = self._widget_to_pdf(pos)
            assert self._resize_orig_rect is not None
            self._resize_rect = self._compute_resize_rect(
                self._resize_orig_rect,
                self._resizing[2],
                now.x - self._drag_start_pdf.x,
                now.y - self._drag_start_pdf.y,
            )
            self._repaint()
            return
        if self._press_pos is not None and self._press_target is not None:
            if (pos - self._press_pos).manhattanLength() > 3:
                self._box_dragging = True
            if self._box_dragging and self._drag_start_pdf is not None:
                now = self._widget_to_pdf(pos)
                self._raw_drag_delta = (
                    now.x - self._drag_start_pdf.x,
                    now.y - self._drag_start_pdf.y,
                )
                self._update_drag_delta(bool(event.modifiers() & Qt.ShiftModifier))
                self.setCursor(Qt.ClosedHandCursor)
                self._repaint()
                return
        if self._drag_origin is not None:
            self._drag_current = pos
            self._repaint()
        elif self._ink_points:
            if (pos - self._ink_points[-1]).manhattanLength() > 2:
                self._ink_points.append(pos)
                self._repaint()
        elif self.tool == TOOL_EDIT and self.document is not None:
            target = self._hit_target(pos)
            if target != self._hover_target:
                self._hover_target = target
                self._repaint()
            handle = self._handle_at(pos)
            cursor_shape = (
                Qt.SizeFDiagCursor if handle in (0, 4)
                else Qt.SizeBDiagCursor if handle in (2, 6)
                else Qt.SizeVerCursor if handle in (1, 5)
                else Qt.SizeHorCursor if handle is not None
                else None
            )
            if cursor_shape is not None:
                self.setCursor(cursor_shape)
            else:
                selected_here = target is not None and target == self._selected
                self.setCursor(
                    Qt.OpenHandCursor if selected_here
                    else Qt.PointingHandCursor if target is not None
                    else Qt.ArrowCursor
                )
        else:
            self.setCursor(Qt.CrossCursor)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.LeftButton or self.document is None:
            return
        if self._resizing is not None:
            kind, index, _handle = self._resizing
            rect = self._resize_rect
            self._resizing = None
            self._resize_orig_rect = None
            self._resize_rect = None
            self._press_pos = None
            self._press_target = None
            self._drag_start_pdf = None
            if rect is not None and kind == "text" and index < len(self._text_blocks):
                cell = self.document.cell_for_rect(self.page_index, self._text_blocks[index][0])
                if cell is not None:
                    rect.x0 = max(cell.x0 - 2, rect.x0)
                    rect.x1 = min(cell.x1 + 2, rect.x1)
                key = self._block_key(self._text_blocks[index][1])
                self._box_overrides[(self.page_index, key)] = fitz.Rect(rect)
                self.edited.emit("已调整编辑框大小：文字将按框宽自动换行")
            self._repaint()
            return
        if self._press_pos is not None:
            target = self._press_target
            was_dragging = self._box_dragging
            dx, dy = self._drag_delta
            click_pos = self._press_pos
            self._press_pos = None
            self._press_target = None
            self._box_dragging = False
            self._drag_start_pdf = None
            self._raw_drag_delta = (0.0, 0.0)
            self._drag_delta = (0.0, 0.0)
            self._snap_info = {}
            self._shift_align = False
            if was_dragging and target is not None and (abs(dx) > 0.2 or abs(dy) > 0.2):
                ok = False
                moved_text = None
                moved_origin = None
                if target[0] == "text" and target[1] < len(self._text_blocks):
                    block = self._text_blocks[target[1]][1]
                    moved_text = block["text"]
                    moved_origin = block["origin"]
                    ok = self.document.move_text_lines(
                        self.page_index, block["lines"], dx, dy
                    )
                elif target[0] == "widget" and target[1] < len(self._widget_boxes):
                    ok = self.document.move_widget(
                        self.page_index, self._widget_boxes[target[1]][1]["xref"], dx, dy
                    )
                self.refresh()
                if ok and moved_text is not None and moved_origin is not None:
                    # 刷新后重新定位被移动的编辑框，保持选中状态
                    for i, (_r, b) in enumerate(self._text_blocks):
                        if (
                            b["text"] == moved_text
                            and abs(b["origin"][0] - (moved_origin[0] + dx)) < 1.0
                            and abs(b["origin"][1] - (moved_origin[1] + dy)) < 1.0
                        ):
                            self._selected = ("text", i)
                            break
                elif ok and target[0] == "widget":
                    self._selected = target
                if ok:
                    self.edited.emit("移动编辑框")
                self._repaint()
                return
            if target is not None:
                if target == self._selected and target[0] == "text":
                    self._open_text_box_editor(target, click_pos)
                else:
                    self._selected = target
                    if target[0] in ("widget", "line"):
                        self._edit_at(click_pos)
                    else:
                        self.edited.emit("已选中编辑框：拖动可移动，双击修改文字")
                self._repaint()
            return
        if self._drag_origin is not None:
            rect = self._drag_rect_pdf()
            self._drag_origin = None
            self._drag_current = None
            if rect is not None and not rect.is_empty and rect.width > 2 and rect.height > 2:
                if self.tool == TOOL_HIGHLIGHT:
                    self.document.add_highlight(self.page_index, rect, DEFAULT_HIGHLIGHT_COLOR)
                    self.edited.emit("添加高亮")
                elif self.tool == TOOL_REPLACE:
                    from PySide6.QtWidgets import QInputDialog

                    text, accepted = QInputDialog.getMultiLineText(
                        self, "替换选区文字", "输入新文字（将用白色覆盖选区）："
                    )
                    if accepted and text.strip():
                        self.document.replace_text(
                            self.page_index, rect, text.strip(), self.font_size, self.text_color
                        )
                        self.edited.emit("替换文字")
            self.refresh()
        elif self._ink_points:
            points = [self._widget_to_pdf(p) for p in self._ink_points]
            self._ink_points = []
            if len(points) >= 2:
                self.document.add_ink(self.page_index, points, self.ink_color)
                self.edited.emit("手写批注")
            self.refresh()

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        if event.modifiers() & Qt.ControlModifier:
            self.zoom_requested.emit(1 if event.angleDelta().y() > 0 else -1)
            event.accept()
        else:
            super().wheelEvent(event)
