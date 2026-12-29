"""生成跨平台、脱敏的行程单结构测试夹具（与真实行程单的字体名、坐标与表格线一致）。

夹具只保留回归测试所需的通用文本与几何结构，不含任何个人行程信息。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pymupdf as fitz

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "tests" / "fixtures" / "trip_fixture.pdf"

DARK = (0x33 / 255, 0x33 / 255, 0x33 / 255)
MUTED = (0x66 / 255, 0x66 / 255, 0x66 / 255)
BLACK = (0.0, 0.0, 0.0)

COL_X = [64.5, 84.8, 114.6, 166.4, 190.8, 319.2, 437.5, 477.8, 510.5, 530.8]
ROW_Y = [321.2, 361.6, 397.4, 433.2, 468.9]


def _fixture_font_path() -> Path | None:
    """优先使用平台原生中文字体（半角数字宽度与真实行程单一致）。"""
    if sys.platform == "darwin":
        return Path("/System/Library/Fonts/STHeiti Medium.ttc")
    if sys.platform == "win32":
        return Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "msyh.ttc"
    return None


def _text(page: fitz.Page, x: float, y: float, text: str, size: float,
          font: str, color: tuple[float, float, float] = MUTED) -> None:
    page.insert_text((x, y), text, fontsize=size, fontname=font, color=color)


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    page = doc.new_page(width=595.275, height=841.875)
    font_path = _fixture_font_path()
    if font_path and font_path.is_file():
        yh = "OPYH"
        page.insert_font(fontname=yh, fontfile=str(font_path))
    else:
        yh = "china-s"
    ht = yh

    # 页眉与下划线填空位
    _text(page, 214.0, 213.8, "滴滴出行-行程单", 22.5, yh, BLACK)
    _text(page, 250.8, 234.8, "DIDI TRAVEL - TRIP TABLE", 7.5, yh, BLACK)
    _text(page, 72.8, 261.1, "姓名：", 9.0, yh, MUTED)
    _text(page, 225.9, 261.1, "工号：", 9.0, yh, MUTED)
    _text(page, 379.0, 261.1, "部门：", 9.0, yh, MUTED)
    _text(page, 417.0, 260.0, "和诶嘿", 12.0, ht, BLACK)
    for x0, x1 in ((108.8, 214.1), (261.9, 367.2), (415.0, 520.3)):
        page.draw_rect(fitz.Rect(x0, 260.4, x1, 260.9), color=None, fill=MUTED)

    _text(page, 58.5, 287.7, "· 申请日期：2026-11-10", 9.0, yh)
    _text(page, 58.5, 301.6, "· 行程人手机号：13800000000", 9.0, yh)
    _text(page, 292.2, 287.7, "· 行程起止日期：2026-10-09 至 2026-10-31", 9.0, yh)
    _text(page, 292.2, 301.6, "· 共3笔行程， 合计198.30元", 9.0, yh)

    # 表格网格：按单元格逐段绘制，与真实行程单的矢量线结构一致
    for y in ROW_Y:
        for x0, x1 in zip(COL_X, COL_X[1:]):
            page.draw_line((x0, y), (x1, y), color=MUTED, width=0.45)
    for x in COL_X:
        for y0, y1 in zip(ROW_Y, ROW_Y[1:]):
            page.draw_line((x, y0), (x, y1), color=MUTED, width=0.45)

    # 表头
    headers = [
        (67.1, "序号"), (92.1, "车型"), (125.5, "上车时间"), (171.1, "城市"),
        (235.7, "起点"), (359.1, "终点"), (440.1, "里程[公里] 金额[元] 备注"),
    ]
    for x, label in headers:
        _text(page, x, 344.3, label, 7.5, yh, BLACK)

    start = "通州区|中国农业银行(北京城市副中心分行)"
    end = "东坝|汇景苑二区-东门"
    rows = [
        (378.0, "1", "快车", "10-10 21:43", "周六", "24.7", "73.60"),
        (413.7, "2", "快车", "10-15 21:51", "周四", "20.4", "73.40"),
        (449.5, "3", "惊喜特价", "10-31 23:96", "周日", "21.6", "51.30"),
    ]
    for y, no, car, time, weekday, dist, amount in rows:
        _text(page, 72.9, y, no, 6.0, yh)
        _text(page, 90.6, y, car, 6.0, yh)
        _text(page, 123.5, y - 0.6, time, 6.0, yh)
        _text(page, 134.4, y + 7.2, weekday, 6.0, yh)
        _text(page, 172.6, y, "北京", 6.0, yh)
        _text(page, 175.6, y + 7.8, "市", 6.0, yh)
        _text(page, 198.2, y + 0.6, start, 6.0, yh)
        _text(page, 342.8, y + 0.8, end, 6.0, yh)
        _text(page, 451.6, y, dist, 6.0, yh)
        _text(page, 486.4, y, amount, 6.0, yh)

    _text(page, 502.2, 760.2, "页码：1/1", 7.5, yh)

    # 嵌入完整系统字体：测试会输入夹具中未出现的新汉字，子集化会导致字形缺失与字体回退
    doc.save(OUT, garbage=3, deflate=True)
    doc.close()
    print("generated:", OUT)


if __name__ == "__main__":
    main()
