"""核心文档层单元测试（无需 GUI）。"""

import pymupdf as fitz
import pytest

from app.pdf_document import PdfDocument


@pytest.fixture
def sample_pdf(tmp_path):
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 100), "Hello OpenPdfPad", fontsize=14)

    widget = fitz.Widget()
    widget.field_type = fitz.PDF_WIDGET_TYPE_TEXT
    widget.field_name = "applicant"
    widget.rect = fitz.Rect(72, 150, 260, 180)
    widget.text_font = "Helv"
    page.add_widget(widget)

    path = tmp_path / "sample.pdf"
    doc.save(path)
    doc.close()
    return path


def test_open_and_render(sample_pdf):
    document = PdfDocument()
    document.open(sample_pdf)
    assert document.page_count == 1
    assert "Hello OpenPdfPad" in document.page_text(0)
    pix = document.render_pixmap(0, 0.5)
    assert pix.width > 0 and pix.height > 0
    document.close()


def test_add_text_undo_redo(sample_pdf):
    document = PdfDocument()
    document.open(sample_pdf)
    assert document.add_text(0, 72, 220, "测试中文内容")
    assert "测试中文内容" in document.page_text(0)
    assert document.can_undo

    document.undo()
    assert "测试中文内容" not in document.page_text(0)
    assert document.can_redo

    document.redo()
    assert "测试中文内容" in document.page_text(0)
    document.close()


def test_highlight_and_ink(sample_pdf):
    document = PdfDocument()
    document.open(sample_pdf)
    document.add_highlight(0, fitz.Rect(70, 82, 220, 105))
    document.add_ink(0, [fitz.Point(300, 300), fitz.Point(330, 320), fitz.Point(360, 310)])
    assert len(list(document.page(0).annots() or [])) == 2
    document.undo()
    assert len(list(document.page(0).annots() or [])) == 1
    document.close()


def test_fill_widget(sample_pdf, tmp_path):
    document = PdfDocument()
    document.open(sample_pdf)
    fields = document.widgets(0)
    assert len(fields) == 1
    assert fields[0]["name"] == "applicant"
    assert document.fill_widget(0, fields[0]["xref"], "张三 北京市朝阳区")
    assert document.widgets(0)[0]["value"] == "张三 北京市朝阳区"
    assert document.can_undo

    document.undo()
    assert document.widgets(0)[0]["value"] in (None, "")
    document.redo()
    assert document.widgets(0)[0]["value"] == "张三 北京市朝阳区"

    out = tmp_path / "filled.pdf"
    document.save_as(out)
    document.close()

    reopened = PdfDocument()
    reopened.open(out)
    assert reopened.widgets(0)[0]["value"] == "张三 北京市朝阳区"
    # 确认已嵌入中文字体并替换了表单外观流
    w = list(reopened.page(0).widgets())[0]
    ap_xref = int(reopened.doc.xref_get_key(w.xref, "AP/N")[1].split()[0])
    assert b"OPPDF_CJK" in reopened.doc.xref_stream(ap_xref)
    reopened.close()


def test_fill_lines_detection(tmp_path):
    """无表单字段的 PDF 中，识别「标签：____」下划线并填入文字。"""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 260), "姓名：", fontsize=12, fontname="china-s")
    page.draw_rect(fitz.Rect(108, 260, 214, 260.8), color=None, fill=(0.4, 0.4, 0.4))
    path = tmp_path / "blanks.pdf"
    doc.save(path)
    doc.close()

    document = PdfDocument()
    document.open(path)
    assert document.widgets(0) == []
    lines = document.fill_lines(0)
    assert len(lines) == 1
    assert lines[0]["label"] == "姓名："
    assert document.add_text(0, lines[0]["rect"][0] + 2, lines[0]["rect"][1] - 12 * 1.15, "张三")
    assert "张三" in document.page_text(0)
    document.close()


def test_replace_text_line_preserves_graphics(tmp_path):
    """编辑已有文字行时，下划线/表格线等矢量元素必须保留。"""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 260), "申请日期：2026-11-10", fontsize=9, fontname="china-s")
    page.draw_rect(fitz.Rect(72, 262, 220, 262.8), color=None, fill=(0.4, 0.4, 0.4))
    path = tmp_path / "line.pdf"
    doc.save(path)
    doc.close()

    document = PdfDocument()
    document.open(path)
    lines = document.text_lines(0)
    assert len(lines) == 1
    assert "2026-11-10" in lines[0]["text"]
    before = len(document.page(0).get_drawings())
    document.replace_text_line(
        0, fitz.Rect(lines[0]["rect"]), lines[0]["origin"], "申请日期：2026-11-25",
        lines[0]["font_size"], lines[0]["color"],
    )
    assert "2026-11-25" in document.page_text(0)
    assert "2026-11-10" not in document.page_text(0)
    assert len(document.page(0).get_drawings()) == before
    document.undo()
    assert "2026-11-10" in document.page_text(0)
    document.close()


def test_replace_text_line_keeps_adjacent_weekday(tmp_path):
    """编辑时间行时，紧邻下一行的星期不能被擦除（字符包围盒可能轻微重叠）。"""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((123.5, 448.4), "10-31 23:43", fontsize=6, fontname="helv")
    page.insert_text((134.4, 456.1), "周六", fontsize=6, fontname="china-s")
    path = tmp_path / "time_cell.pdf"
    doc.save(path)
    doc.close()

    document = PdfDocument()
    document.open(path)
    lines = document.text_lines(0)
    time_line = next(line for line in lines if "23:43" in line["text"])
    assert "10-31 23:43" in time_line["text"]
    document.replace_text_line(
        0, fitz.Rect(time_line["bbox"]), time_line["origin"],
        "10-30 23:43", time_line["font_size"], time_line["color"],
    )
    text = document.page_text(0)
    assert "10-30 23:43" in text
    assert "10-31 23:43" not in text
    assert "周六" in text
    document.close()


def test_replace_text(sample_pdf):
    document = PdfDocument()
    document.open(sample_pdf)
    assert "Hello OpenPdfPad" in document.page_text(0)
    document.replace_text(0, fitz.Rect(68, 82, 250, 107), "Replaced Title")
    assert "Hello OpenPdfPad" not in document.page_text(0)
    assert "Replaced Title" in document.page_text(0)
    document.close()


def test_page_operations(sample_pdf, tmp_path):
    document = PdfDocument()
    document.open(sample_pdf)
    document.insert_blank_page(0)
    assert document.page_count == 2
    document.rotate_page(0, 90)
    assert document.page(0).rotation == 90
    document.delete_page(0)
    assert document.page_count == 1
    assert "Hello OpenPdfPad" in document.page_text(0)

    out = tmp_path / "saved.pdf"
    document.save_as(out)
    assert not document.dirty
    document.close()

    reopened = PdfDocument()
    reopened.open(out)
    assert "Hello OpenPdfPad" in reopened.page_text(0)
    reopened.close()


def test_save_in_place_keeps_document_editable(sample_pdf):
    """覆盖保存原路径时，必须先释放 Windows 文件句柄，且保存后仍可继续编辑。"""
    document = PdfDocument()
    document.open(sample_pdf)
    assert document.add_text(0, 72, 220, "原位保存测试")
    document.save_as(sample_pdf)
    assert not document.dirty
    assert "原位保存测试" in document.page_text(0)
    assert document.add_text(0, 72, 260, "继续编辑")
    document.save_as(sample_pdf)
    document.undo()
    assert "继续编辑" not in document.page_text(0)
    document.close()

    reopened = PdfDocument()
    reopened.open(sample_pdf)
    assert "原位保存测试" in reopened.page_text(0)
    assert "继续编辑" in reopened.page_text(0)
    reopened.close()


@pytest.mark.skipif(
    not __import__("os").path.isfile(r"C:\Windows\Fonts\msyh.ttc"),
    reason="需要 Windows 微软雅黑字体",
)
def test_edit_after_subsetted_save_keeps_new_glyphs(tmp_path):
    """保存子集化后再次编辑输入新汉字（周四→周五），不能变成方框缺字。"""
    src = tmp_path / "weekday.pdf"
    doc = fitz.open()
    page = doc.new_page(width=300, height=200)
    page.insert_font(fontname="MicrosoftYaHei", fontfile=r"C:\Windows\Fonts\msyh.ttc")
    page.insert_text((72, 100), "周四", fontsize=10, fontname="MicrosoftYaHei")
    doc.save(src)
    doc.close()

    def edit_weekday(target: str, out):
        document = PdfDocument()
        document.open(src)
        line = next(l for l in document.text_lines(0) if l["text"].strip() == "周四")
        document.replace_text_line(
            0, fitz.Rect(line["bbox"]), line["origin"], target,
            line["font_size"], line["color"], 0,
            font_name=line["font_name"], bold=line["bold"],
        )
        document.save_as(out)
        document.close()

    first = tmp_path / "first.pdf"
    edit_weekday("周五", first)
    reopened = PdfDocument()
    reopened.open(first)
    assert "周五" in reopened.page_text(0)
    line = next(l for l in reopened.text_lines(0) if l["text"].strip() == "周五")
    assert line["font_name"].startswith("Microsoft YaHei")
    reopened.close()

    # 用已保存（字体已子集化）的文件作为源再次编辑一个新字
    src = first
    second = tmp_path / "second.pdf"
    document = PdfDocument()
    document.open(src)
    line = next(l for l in document.text_lines(0) if l["text"].strip() == "周五")
    document.replace_text_line(
        0, fitz.Rect(line["bbox"]), line["origin"], "周六",
        line["font_size"], line["color"], 0,
        font_name=line["font_name"], bold=line["bold"],
    )
    document.save_as(second)
    document.close()

    check = fitz.open(second)
    assert "周六" in check[0].get_text()
    assert "\ufffd" not in check[0].get_text()
    check.close()


def test_table_cells_exclude_header_and_wrap_inside_cell():
    """表格单元格识别不得把页眉下划线与表格线交叉拼成虚假窄单元格。"""
    src = r"C:\Users\shenr\OneDrive\Desktop\十月滴滴出行行程单.pdf"
    if not __import__("os").path.isfile(src):
        pytest.skip("缺少真实行程单样例")
    document = PdfDocument()
    document.open(src)
    cells = document.table_cells(0)
    assert len(cells) >= 20
    header = next(b for b in document.text_blocks(0) if "申请日期" in b["text"])
    assert document.cell_for_rect(0, fitz.Rect(header["rect"])) is None
    trip = next(
        b for b in document.text_blocks(0)
        if "通州区" in b["text"] and abs(b["origin"][1] - 414) < 3
    )
    cell = document.cell_for_rect(0, fitz.Rect(trip["rect"]))
    assert cell is not None and cell.width >= 100 and cell.y0 >= 300
    document.close()
