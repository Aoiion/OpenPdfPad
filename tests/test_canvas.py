"""画布交互回归测试（Adobe 式编辑框：选中、拖拽、Shift 对齐、双击编辑）。"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf as fitz
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QPlainTextEdit

from app.canvas import PdfCanvas
from app.pdf_document import PdfDocument

ROOT = Path(__file__).resolve().parent.parent
FIXTURE_PDF = ROOT / "tests" / "fixtures" / "trip_fixture.pdf"
WINDOWS_TRIP_PDF = Path(r"C:\Users\shenr\OneDrive\Desktop\十月滴滴出行行程单.pdf")


@pytest.fixture(scope="module")
def qapp():
    return QApplication([])


@pytest.fixture
def trip_pdf_path() -> Path:
    """跨平台样例路径：环境变量 > Windows 真实行程单 > 按需生成的脱敏夹具。"""
    override = os.environ.get("OPPDF_TEST_PDF")
    if override and Path(override).is_file():
        return Path(override)
    if WINDOWS_TRIP_PDF.is_file():
        return WINDOWS_TRIP_PDF
    if not FIXTURE_PDF.is_file():
        import subprocess
        import sys

        subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "make_test_fixture.py")],
            check=True,
            cwd=ROOT,
        )
    if FIXTURE_PDF.is_file():
        return FIXTURE_PDF
    pytest.skip("缺少行程单测试样例")
    raise AssertionError("unreachable")


@pytest.fixture
def trip_doc(trip_pdf_path):
    doc = PdfDocument()
    doc.open(trip_pdf_path)
    yield doc
    doc.close()


def _send(canvas, kind, pos, buttons=Qt.LeftButton, modifiers=Qt.NoModifier):
    event = QMouseEvent(kind, QPointF(pos), Qt.LeftButton, buttons, modifiers)
    handler = {
        QEvent.MouseButtonPress: canvas.mousePressEvent,
        QEvent.MouseMove: canvas.mouseMoveEvent,
        QEvent.MouseButtonRelease: canvas.mouseReleaseEvent,
    }[kind]
    handler(event)


def test_select_drag_shift_align_and_edit(qapp, trip_doc):
    canvas = PdfCanvas()
    canvas.set_document(trip_doc, 0)
    canvas.resize(1000, 1300)
    canvas.show()

    idx = next(
        i for i, (_r, info) in enumerate(canvas._text_blocks)
        if "10-10 21:43" in info["text"]
    )
    block_info = canvas._text_blocks[idx][1]
    assert "周六" in block_info["text"]
    before_font = next(
        line["font_name"] for line in trip_doc.text_lines(0)
        if "10-10 21:43" in line["text"]
    )
    center = canvas._pdf_to_widget(canvas._text_blocks[idx][0]).center()

    # 单击选中编辑框（不立即弹输入）
    _send(canvas, QEvent.MouseButtonPress, center)
    _send(canvas, QEvent.MouseButtonRelease, center)
    assert canvas._selected == ("text", idx)
    assert canvas._field_editor is None

    # 按住 Shift 拖动：锁定水平方向，显示对齐参考线
    shifted = center + QPointF(25, 18)
    _send(canvas, QEvent.MouseButtonPress, center)
    _send(canvas, QEvent.MouseMove, shifted, modifiers=Qt.ShiftModifier)
    assert canvas._box_dragging
    assert canvas._shift_align
    assert abs(canvas._drag_delta[1]) < 1e-6
    _send(canvas, QEvent.MouseButtonRelease, shifted, modifiers=Qt.ShiftModifier)
    assert canvas._selected is not None

    # 再次点击已选中的编辑框打开内联编辑器，保持原字体
    sel_idx = canvas._selected[1]
    sel_center = canvas._pdf_to_widget(canvas._text_blocks[sel_idx][0]).center()
    _send(canvas, QEvent.MouseButtonPress, sel_center)
    _send(canvas, QEvent.MouseButtonRelease, sel_center)
    assert canvas._field_editor is not None
    assert "10-10 21:43" in canvas._field_editor.text()
    assert "周六" in canvas._field_editor.text()  # Adobe 式整框编辑，保留第二行
    canvas._field_editor.setText("11-10 22:43\n周六")
    canvas._commit_field_editor()

    lines = [line for line in trip_doc.text_lines(0) if "22:43" in line["text"]]
    assert len(lines) == 1
    assert lines[0]["font_name"] == before_font
    assert any(line["text"] == "周六" for line in trip_doc.text_lines(0))
    canvas.close()


def test_fill_line_edit_preserves_style(qapp, trip_doc):
    canvas = PdfCanvas()
    canvas.set_document(trip_doc, 0)
    canvas.resize(1000, 1300)
    canvas.show()

    idx = next(
        i for i, (_r, info) in enumerate(canvas._fill_lines)
        if "部门" in info["label"]
    )
    center = canvas._pdf_to_widget(canvas._fill_lines[idx][0]).center()
    _send(canvas, QEvent.MouseButtonPress, center)
    _send(canvas, QEvent.MouseButtonRelease, center)
    assert canvas._field_editor is not None
    assert canvas._field_editor.text() == "和诶嘿"
    before_font = canvas._field_font_name
    canvas._field_editor.setText("和某某")
    canvas._commit_field_editor()

    hits = [line for line in trip_doc.text_lines(0) if "和" in line["text"]]
    assert hits[0]["font_name"] == before_font
    assert [h["text"] for h in hits] == ["和某某"]
    canvas.close()


def test_edit_line_never_blanks_other_boxes(qapp, trip_doc):
    """编辑单行后，其他行必须完整保留，且不会把同一行拆成两个编辑框。"""
    canvas = PdfCanvas()
    canvas.set_document(trip_doc, 0)
    canvas.resize(1000, 1300)
    canvas.show()
    before = trip_doc.text_lines(0)
    before_texts = {line["text"] for line in before}
    before_blocks = len(canvas._text_blocks)

    idx = next(
        i for i, (_r, info) in enumerate(canvas._text_blocks)
        if "通州区|中国农业银行" in info["text"] and info["rect"][1] > 400
    )
    box = canvas._text_blocks[idx][0]
    center = canvas._pdf_to_widget(box).center()
    _send(canvas, QEvent.MouseButtonPress, center)
    _send(canvas, QEvent.MouseButtonRelease, center)
    _send(canvas, QEvent.MouseButtonPress, center)
    _send(canvas, QEvent.MouseButtonRelease, center)
    assert canvas._field_editor is not None
    canvas._field_editor.setText("通州区|中国农业")
    canvas._commit_field_editor()
    canvas.refresh_if_needed()

    after = trip_doc.text_lines(0)
    after_texts = {line["text"] for line in after}
    # 除目标行自身之外，所有行必须一字不差地保留
    lost = before_texts - after_texts
    assert lost == {"通州区|中国农业银行(北京城市副中心分行)"} or not lost
    assert "通州区|中国农业" in after_texts
    assert "周六" in after_texts
    assert "滴滴出行-行程单" in after_texts
    assert "10-15 21:51" in after_texts
    assert len(canvas._text_blocks) == before_blocks
    canvas.close()


def test_fill_line_can_be_cleared_to_blank(qapp, trip_doc):
    """下划线填空位允许清空为空白，不必强制输入文字。"""
    canvas = PdfCanvas()
    canvas.set_document(trip_doc, 0)
    canvas.resize(1000, 1300)
    canvas.show()
    idx = next(
        i for i, (_r, info) in enumerate(canvas._fill_lines)
        if "部门" in info["label"]
    )
    center = canvas._pdf_to_widget(canvas._fill_lines[idx][0]).center()
    _send(canvas, QEvent.MouseButtonPress, center)
    _send(canvas, QEvent.MouseButtonRelease, center)
    assert canvas._field_editor.text() == "和诶嘿"
    canvas._field_editor.setText("")
    canvas._commit_field_editor()
    canvas.refresh_if_needed()

    texts = [line["text"] for line in trip_doc.text_lines(0)]
    assert "和诶嘿" not in texts
    assert "部门：" in texts and "姓名：" in texts
    canvas.close()


def test_shift_drag_shows_adobe_smart_guides(qapp, trip_doc):
    """Shift 拖拽时按其他框边缘/中心吸附，并显示参考线与间距标注。"""
    canvas = PdfCanvas()
    canvas.set_document(trip_doc, 0)
    canvas.resize(1000, 1300)
    canvas.show()
    idx = next(
        i for i, (_r, info) in enumerate(canvas._text_blocks)
        if "10-10 21:43" in info["text"]
    )
    center = canvas._pdf_to_widget(canvas._text_blocks[idx][0]).center()
    _send(canvas, QEvent.MouseButtonPress, center)
    _send(canvas, QEvent.MouseMove, center + QPointF(20, 14), modifiers=Qt.ShiftModifier)
    assert abs(canvas._drag_delta[1]) < 1e-6
    assert canvas._snap_info["lines"], "应显示与其他框对齐的参考线"
    assert canvas._snap_info["spacings"], "应显示与邻近框的间距标注"
    _send(canvas, QEvent.MouseButtonRelease, center + QPointF(20, 14), modifiers=Qt.ShiftModifier)
    canvas.close()


def test_render_cache_avoids_duplicate_work(qapp, trip_doc):
    """文档版本未变时，重复刷新不得重新解析或重渲染整页。"""
    canvas = PdfCanvas()
    canvas.set_document(trip_doc, 0)
    canvas.resize(1000, 1300)
    original = trip_doc.render_pixmap
    calls = []

    def counting_render(index, scale=1.0):
        calls.append((index, scale))
        return original(index, scale)

    trip_doc.render_pixmap = counting_render
    canvas._rendered_key = ()
    canvas.refresh()
    assert len(calls) == 1
    canvas.refresh()
    canvas.refresh_if_needed()
    assert len(calls) == 1
    trip_doc.render_pixmap = original
    canvas.close()


def _line_keys(doc):
    return {
        (round(line["origin"][0], 1), round(line["origin"][1], 1), line["text"])
        for line in doc.text_lines(0)
    }


def test_edit_single_box_never_blanks_other_boxes(qapp, trip_doc, trip_pdf_path):
    """编辑上车时间/起点/周六等紧邻行时，其他编辑栏一字不丢且渲染不空白。"""
    with open(trip_pdf_path, "rb") as src:
        raw = src.read()
    doc = PdfDocument()
    doc._replace_doc(fitz.open(stream=raw, filetype="pdf"), None)
    try:
        edit_canvas = PdfCanvas()
        edit_canvas.set_document(doc, 0)
        edit_canvas.resize(1000, 1300)

        def edit_block(match, new_text):
            idx = next(
                i for i, (_r, info) in enumerate(edit_canvas._text_blocks)
                if match in info["text"]
            )
            rect = edit_canvas._text_blocks[idx][0]
            pos = edit_canvas._pdf_to_widget(rect).center()
            for _ in range(2):
                _send(edit_canvas, QEvent.MouseButtonPress, pos)
                _send(edit_canvas, QEvent.MouseButtonRelease, pos)
            assert edit_canvas._field_editor is not None
            edit_canvas._field_editor.setText(new_text)
            edit_canvas._commit_field_editor()
            edit_canvas.refresh_if_needed()

        # 依次编辑紧邻行、同水平带不同列、以及上下 bbox 重叠的行
        edit_block("10-10 21:43", "10-11 21:43\n周六")
        edit_block("周六", "10-11 21:43\n周日")
        edit_block("10-15 21:51", "10-16 21:51")
        assert "通州区|中国农业银行(北京城市副中心分行)" in doc.page_text(0)
        assert doc.page_text(0).count("东坝|汇景苑二区-东门") >= 3

        # 渲染图像中三个起点行都必须有深色文字像素，不能出现空白栏
        pix = doc.render_pixmap(0, 2.0)
        stride = pix.stride
        for y in (372, 407, 443):
            x0, x1 = int(198 * 2), int(312 * 2)
            dark = sum(
                1
                for yy in range(int(y * 2), int((y + 9) * 2))
                for xx in range(x0, x1)
                if pix.samples[yy * stride + xx * 3] < 180
            )
            assert dark > 20, f"起点行 y={y} 不应为空白"

        edit_canvas.close()
    finally:
        doc.close()


def test_sequential_edits_never_drop_original_lines(qapp, trip_doc, trip_pdf_path):
    """连续多次编辑后，任何未被直接编辑的原始行都不得意外消失。"""
    import random

    with open(trip_pdf_path, "rb") as src:
        raw = src.read()
    doc = PdfDocument()
    doc._replace_doc(fitz.open(stream=raw, filetype="pdf"), None)
    try:
        canvas = PdfCanvas()
        canvas.set_document(doc, 0)
        canvas.resize(1000, 1300)
        random.seed(42)
        for step in range(30):
            blocks = list(canvas._text_blocks)
            rect = blocks[random.randrange(len(blocks))][0]
            before = _line_keys(doc)
            pos = canvas._pdf_to_widget(rect).center()
            for _ in range(2):
                _send(canvas, QEvent.MouseButtonPress, pos)
                _send(canvas, QEvent.MouseButtonRelease, pos)
            if canvas._field_editor is None:
                continue
            canvas._field_editor.setText(
                random.choice(["测试", "10-10 21:43", "", "通州区|中国农业银行(北京城市副中心分行)", "周五"])
            )
            canvas._commit_field_editor()
            canvas.refresh_if_needed()
            after = _line_keys(doc)
            for key in before - after:
                ox, oy, _text = key
                assert rect.x0 - 3 <= ox <= rect.x1 + 3 and rect.y0 - 3 <= oy <= rect.y1 + 3, (
                    f"第 {step} 步意外删除其他编辑栏：{key}"
                )
        canvas.close()
    finally:
        doc.close()


def test_show_boxes_overlay_never_blanks_text(qapp, trip_doc):
    """显示/选中/拖拽任一编辑框时，所有其他编辑栏的文字像素必须完整保留。"""
    canvas = PdfCanvas()
    canvas.set_document(trip_doc, 0)
    canvas.set_show_boxes(True)
    canvas.resize(1000, 1300)
    canvas.refresh()
    assert canvas._base_image is not None
    assert canvas._page_pixmap is not None
    k = canvas._scale * canvas._dpr
    lines = [line for line in trip_doc.text_lines(0) if line["text"].strip()]

    def assert_text_visible(stage: str):
        img = canvas._page_pixmap.toImage()
        for line in lines:
            x0, y0, x1, y1 = line["bbox"]
            crop = img.copy(
                int(x0 * k), int(y0 * k),
                max(1, int((x1 - x0) * k)), max(1, int((y1 - y0) * k)),
            )
            dark = False
            for y in range(crop.height()):
                row = bytes(crop.constScanLine(y))
                for x in range(0, len(row), 4):
                    if row[x] < 170 or row[x + 1] < 170 or row[x + 2] < 170:
                        dark = True
                        break
                if dark:
                    break
            assert dark, f"{stage}：文字行在叠加编辑框后不应变空白：{line['text']!r}"

    assert_text_visible("显示外框")
    # 逐个选中编辑框：选中框会绘制 8 个白色实心控制点，画刷若未被隔离，
    # 紧跟其后的所有 drawRect 都会把后续编辑框整块填成白色。
    for idx in range(len(canvas._text_blocks)):
        canvas._selected = ("text", idx)
        canvas._repaint()
        assert_text_visible(f"选中第 {idx} 个编辑框")
    # 拖拽与缩放状态下的参考线/控制点同样不得擦除页面文字
    canvas._selected = ("text", 5)
    canvas._box_dragging = True
    canvas._snap_info = {"lines": [], "spacings": []}
    canvas._repaint()
    assert_text_visible("拖拽对齐")
    canvas._box_dragging = False
    canvas._resizing = ("text", 5, 4)
    canvas._resize_rect = fitz.Rect(canvas._text_blocks[5][0])
    canvas._repaint()
    assert_text_visible("控制点缩放")
    canvas.close()


def test_resize_handle_and_wrapped_text(qapp, trip_doc):
    """拖动控制点可调整编辑框大小，长文本按框宽换行且不溢出单元格。"""
    canvas = PdfCanvas()
    canvas.set_document(trip_doc, 0)
    canvas.resize(1000, 1300)

    idx = next(
        i for i, (_r, info) in enumerate(canvas._text_blocks)
        if "东坝|汇景苑二区-东门" in info["text"] and info["rect"][1] > 440
    )
    rect = canvas._text_blocks[idx][0]
    center = canvas._pdf_to_widget(rect).center()
    _send(canvas, QEvent.MouseButtonPress, center)
    _send(canvas, QEvent.MouseButtonRelease, center)
    assert canvas._selected == ("text", idx)

    # 拖动右下角控制点把框加宽 24pt
    handle = canvas._handle_points(canvas._pdf_to_widget(rect))[4]
    _send(canvas, QEvent.MouseButtonPress, handle)
    _send(canvas, QEvent.MouseMove, handle + QPointF(32, 0))
    _send(canvas, QEvent.MouseButtonRelease, handle + QPointF(32, 0))
    override = canvas._box_overrides.get(
        (0, canvas._block_key(canvas._text_blocks[idx][1]))
    )
    assert override is not None and override.width > rect.width + 10

    # 编辑为更长的地址，按单元格宽度自动换行，不越过单元格右边界
    pos = canvas._pdf_to_widget(canvas._text_blocks[idx][0]).center()
    _send(canvas, QEvent.MouseButtonPress, pos)
    _send(canvas, QEvent.MouseButtonRelease, pos)
    assert canvas._field_editor is not None
    assert canvas._field_editor.lineWrapMode() == QPlainTextEdit.WidgetWidth
    canvas._field_editor.setText("通州区|中国农业银行(北京城市副中心分行)")
    canvas._commit_field_editor()
    canvas.refresh_if_needed()

    cell = trip_doc.cell_for_rect(0, rect)
    assert cell is not None
    new_lines = [
        line for line in trip_doc.text_lines(0)
        if 440 < line["origin"][1] < 468 and 320 < line["origin"][0] < 437
    ]
    assert len(new_lines) >= 2, "长文本应按框宽自动换行"
    assert all(fitz.Rect(line["bbox"]).x1 <= cell.x1 + 1 for line in new_lines)
    canvas.close()
