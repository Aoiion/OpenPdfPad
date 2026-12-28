"""生成一份带表单字段的中文示例 PDF，用于快速试用 OpenPdfPad。"""

from __future__ import annotations

import pymupdf as fitz

FONT = "china-s"
BORDER = (0.25, 0.50, 0.85)
FILL = (0.94, 0.97, 1.0)


def main() -> None:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 76), "差旅费用报销单（示例）", fontsize=18, fontname=FONT)
    page.insert_text(
        (72, 108),
        "提示：选择「选择 / 填表」工具，点击浅蓝色输入框即可直接输入",
        fontsize=10,
        fontname=FONT,
        color=(0.40, 0.40, 0.40),
    )

    fields = [
        ("姓名", 150, 26),
        ("部门", 215, 26),
        ("出差日期", 280, 26),
        ("报销金额", 345, 26),
        ("出差事由", 410, 42),
    ]
    for label, y, height in fields:
        page.insert_text((72, y + 18), label + "：", fontsize=12, fontname=FONT)
        widget = fitz.Widget()
        widget.field_type = fitz.PDF_WIDGET_TYPE_TEXT
        widget.field_name = label
        widget.rect = fitz.Rect(152, y, 500, y + height)
        widget.text_fontsize = 11
        widget.border_color = BORDER
        widget.border_width = 0.8
        widget.fill_color = FILL
        page.add_widget(widget)

    agree = fitz.Widget()
    agree.field_type = fitz.PDF_WIDGET_TYPE_CHECKBOX
    agree.field_name = "已核对票据"
    agree.rect = fitz.Rect(72, 490, 90, 508)
    agree.border_color = BORDER
    agree.border_width = 1.0
    agree.fill_color = FILL
    page.add_widget(agree)
    page.insert_text((100, 504), "已核对票据", fontsize=12, fontname=FONT)

    doc.save("sample_form.pdf", garbage=3, deflate=True)
    doc.close()
    print("已生成 sample_form.pdf")


if __name__ == "__main__":
    main()
