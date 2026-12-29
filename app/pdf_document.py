"""PDF 文档核心层：加载、渲染、编辑、撤销/重做与保存。

只依赖 PyMuPDF，不依赖 Qt，便于单元测试与后续复用。
"""

from __future__ import annotations

import os
import re
import struct
import sys
import tempfile
from pathlib import Path

import pymupdf as fitz  # PyMuPDF（新版本推荐 pymupdf 命名空间，用法与 fitz 一致）

from .constants import (
    DEFAULT_FONT_SIZE,
    DEFAULT_HIGHLIGHT_COLOR,
    DEFAULT_INK_COLOR,
    DEFAULT_TEXT_COLOR,
    MAX_UNDO_STEPS,
)

_CJK_FONT_NAME = "OPPDF_CJK"
_CJK_FONT_PATH: str | None = None
_MATCH_FONT_NAME = "OPPDF_MATCH"

# 常见 PDF 字体名 → Windows 系统完整字体文件（常规 / 粗体）。
# 既用于 Windows 匹配，也用于在其他平台优先查找用户自行安装的同名原字体。
_WINDOWS_FONT_CANDIDATES: dict[str, tuple[str, str]] = {
    "microsoftyahei": ("msyh.ttc", "msyhbd.ttc"),
    "microsoftyaheiuil": ("msyh.ttc", "msyhbd.ttc"),
    "msyh": ("msyh.ttc", "msyhbd.ttc"),
    "simsun": ("simsun.ttc", "simsun.ttc"),
    "nsimsun": ("simsun.ttc", "simsun.ttc"),
    "simhei": ("simhei.ttf", "simhei.ttf"),
    "dengxian": ("Deng.ttf", "Dengb.ttf"),
    "arial": ("arial.ttf", "arialbd.ttf"),
    "helvetica": ("arial.ttf", "arialbd.ttf"),
    "timesnewroman": ("times.ttf", "timesbd.ttf"),
    "calibri": ("calibri.ttf", "calibrib.ttf"),
    "segoeui": ("segoeui.ttf", "segoeuib.ttf"),
    "consolas": ("consola.ttf", "consolab.ttf"),
    # macOS 原生字体名（处理由 macOS 生成的 PDF 时保持再编辑字体一致）
    "pingfangsc": ("msyh.ttc", "msyhbd.ttc"),
    "pingfanghk": ("msyh.ttc", "msyhbd.ttc"),
    "pingfangtc": ("msyh.ttc", "msyhbd.ttc"),
    "songtisc": ("simsun.ttc", "simsun.ttc"),
    "stheiti": ("simhei.ttf", "simhei.ttf"),
}

# macOS 系统字体映射：未安装原字体时选用字形与字重最接近的完整字体。
# 若用户在 ~/Library/Fonts 或 /Library/Fonts 安装了 msyh.ttc 等原字体，
# 上方 _WINDOWS_FONT_CANDIDATES 的原文件名会优先命中，实现完全一致的还原。
_MACOS_FONT_CANDIDATES: dict[str, tuple[str, str]] = {
    # 苹方 ToUnicode 会把「行」映射为兼容区 U+F908，冬青黑体/黑体的编码映射更标准
    "microsoftyahei": ("STHeiti Medium.ttc", "STHeiti Medium.ttc"),
    "microsoftyaheiuil": ("STHeiti Medium.ttc", "STHeiti Medium.ttc"),
    "msyh": ("STHeiti Medium.ttc", "STHeiti Medium.ttc"),
    "simsun": ("Songti.ttc", "Songti.ttc"),
    "nsimsun": ("Songti.ttc", "Songti.ttc"),
    "simhei": ("STHeiti Medium.ttc", "STHeiti Medium.ttc"),
    "dengxian": ("STHeiti Medium.ttc", "STHeiti Medium.ttc"),
    "arial": ("Arial.ttf", "Arial Bold.ttf"),
    "helvetica": ("Arial.ttf", "Arial Bold.ttf"),
    "timesnewroman": ("Times New Roman.ttf", "Times New Roman Bold.ttf"),
    "calibri": ("Arial.ttf", "Arial Bold.ttf"),
    "segoeui": ("Arial.ttf", "Arial Bold.ttf"),
    "consolas": ("Courier New.ttf", "Courier New Bold.ttf"),
    "pingfangsc": ("STHeiti Medium.ttc", "STHeiti Medium.ttc"),
    "pingfanghk": ("STHeiti Medium.ttc", "STHeiti Medium.ttc"),
    "pingfangtc": ("STHeiti Medium.ttc", "STHeiti Medium.ttc"),
    "songtisc": ("Songti.ttc", "Songti.ttc"),
    "hiraginosansgb": ("Hiragino Sans GB.ttc", "Hiragino Sans GB.ttc"),
    "stheiti": ("STHeiti Medium.ttc", "STHeiti Medium.ttc"),
}
# PyMuPDF 写出子集字体时会把完整字体名带后缀写成
# "Microsoft YaHei Regular" / "Microsoft YaHei Bold" 等，需要归一到字体家族。
_FONT_STYLE_SUFFIXES = (
    "semilight", "demilight", "extralight", "ultralight", "light",
    "semibold", "demibold", "extrabold", "ultrabold", "black", "heavy",
    "medium", "regular", "bold", "italic", "oblique", "condensed",
)
# macOS TTC 集合内简体中文/常规与粗体字面索引（fitz.Font(fontfile=...) 默认取 face 0，
# 而 STHeiti Medium.ttc 的 face 0 是繁体 Heiti TC Medium，与简体原文视觉不符）
_MACOS_TTC_FACES: dict[str, tuple[int, int]] = {
    "STHeiti Medium.ttc": (1, 1),      # Heiti SC Medium
    "STHeiti Light.ttc": (1, 1),       # Heiti SC Light
    "Songti.ttc": (6, 1),              # Songti SC Regular / Bold
    "Hiragino Sans GB.ttc": (0, 2),    # W3 / W6
    "PingFang.ttc": (5, 5),            # PingFang SC Medium
}
_TTC_FACE_CACHE: dict[tuple[str, int], bytes] = {}
_MATCH_FONT_CACHE: dict[tuple[str, bool], tuple[str, fitz.Font] | None] = {}


def _normalize_basefont(font: str) -> str:
    """去掉子集前缀（如 ABCDEF+MicrosoftYaHei）、样式后缀与标点。"""
    if "+" in font:
        font = font.split("+", 1)[1]
    name = re.sub(r"[^a-z0-9]", "", font.lower())
    changed = True
    while changed:
        changed = False
        for suffix in _FONT_STYLE_SUFFIXES:
            if name.endswith(suffix) and len(name) > len(suffix):
                name = name[: -len(suffix)]
                changed = True
                break
    return name


def _system_font_dirs() -> list[Path]:
    """返回当前平台的字体搜索目录（用户安装目录优先于系统目录）。"""
    dirs: list[Path] = []
    override = os.environ.get("OPPDF_FONT_DIR")
    if override:
        dirs.extend(Path(p) for p in override.split(os.pathsep) if p.strip())
    if sys.platform == "win32":
        dirs.append(Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts")
    elif sys.platform == "darwin":
        dirs.extend([
            Path.home() / "Library" / "Fonts",
            Path("/Library/Fonts"),
            Path("/System/Library/Fonts/Supplemental"),
            Path("/System/Library/Fonts"),
        ])
    else:
        dirs.extend([
            Path.home() / ".local" / "share" / "fonts",
            Path("/usr/local/share/fonts"),
            Path("/usr/share/fonts"),
        ])
    return dirs


def _find_font_file(filename: str) -> Path | None:
    """在字体目录中查找指定文件名（文件名大小写不敏感）。"""
    target = filename.casefold()
    for directory in _system_font_dirs():
        if not directory.is_dir():
            continue
        direct = directory / filename
        if direct.is_file():
            return direct
        try:
            for child in directory.iterdir():
                if child.is_file() and child.name.casefold() == target:
                    return child
        except OSError:
            continue
    return None


def _platform_font_candidates() -> dict[str, tuple[str, str]]:
    return _MACOS_FONT_CANDIDATES if sys.platform == "darwin" else _WINDOWS_FONT_CANDIDATES


def _extract_ttc_face(path: Path, face_index: int) -> bytes | None:
    """从 TTC 字体集合中抽出指定字面，生成独立 sfnt 字体字节流。"""
    cache_key = (str(path), face_index)
    if cache_key in _TTC_FACE_CACHE:
        return _TTC_FACE_CACHE[cache_key]
    try:
        data = path.read_bytes()
        tag, _major, _minor, count = struct.unpack_from(">4sHHI", data, 0)
        if tag != b"ttcf" or face_index >= count:
            return None
        offset = struct.unpack_from(">I", data, 12 + face_index * 4)[0]
        sfnt = data[offset:offset + 12]
        num_tables = struct.unpack_from(">H", data, offset + 4)[0]
        records = [
            struct.unpack_from(">4sIII", data, offset + 12 + i * 16)
            for i in range(num_tables)
        ]
        head_size = 12 + 16 * num_tables
        directory = bytearray(sfnt)
        body = bytearray()
        for t_tag, check, t_off, t_len in records:
            directory.extend(struct.pack(">4sIII", t_tag, check, head_size + len(body), t_len))
            body.extend(data[t_off:t_off + t_len])
            while len(body) % 4:
                body.append(0)
        result = bytes(directory + body)
    except (OSError, struct.error):
        return None
    _TTC_FACE_CACHE[cache_key] = result
    return result


def _load_font_candidate(path: Path) -> tuple[str, fitz.Font] | None:
    """加载系统字体；TTC 按平台字面表选择简体中文字面。"""
    faces = _MACOS_TTC_FACES.get(path.name) if sys.platform == "darwin" else None
    if faces is not None:
        face_index = faces[0]
        buffer = _extract_ttc_face(path, face_index)
        if buffer is not None:
            try:
                return (f"{path}#face={face_index}", fitz.Font(fontbuffer=buffer))
            except (OSError, RuntimeError, ValueError):
                pass
    try:
        return (str(path), fitz.Font(fontfile=str(path)))
    except (OSError, RuntimeError, ValueError):
        return None


def _match_system_font(font_name: str, bold: bool = False) -> tuple[str, fitz.Font] | None:
    """按原 PDF 字体名匹配系统完整字体，返回 (字体资源键, fitz.Font)。"""
    if not font_name:
        return None
    key = (_normalize_basefont(font_name), bool(bold))
    if key in _MATCH_FONT_CACHE:
        return _MATCH_FONT_CACHE[key]
    family = key[0]
    candidates = _platform_font_candidates()
    pair = candidates.get(family)
    if pair is None:
        # 兼容 "MicrosoftYaHeiRegular" 等未知后缀：按已知家族前缀匹配
        for known_family, candidate in candidates.items():
            if family.startswith(known_family):
                pair = candidate
                break
    filenames: list[str] = []
    # 优先尝试原字体文件名：跨平台安装同名字体时字形与字宽完全一致
    original = _WINDOWS_FONT_CANDIDATES.get(family)
    if original:
        filenames.append(original[1] if bold else original[0])
    if pair:
        filenames.append(pair[1] if bold else pair[0])
        if pair[0] != pair[1]:
            filenames.append(pair[0] if bold else pair[1])
    result = None
    for filename in dict.fromkeys(filenames):
        path = _find_font_file(filename)
        if path is None:
            continue
        result = _load_font_candidate(path)
        if result is not None:
            break
    _MATCH_FONT_CACHE[key] = result
    return result


def _cjk_font(text: str) -> str:
    """内置中文字体：含中文时用 china-s，纯西文用 helv。"""
    return "china-s" if any(ord(ch) > 127 for ch in text) else "helv"


def _cjk_ttf_path() -> str:
    """导出 PyMuPDF 内置 Droid Sans Fallback 供嵌入 PDF 表单使用。"""
    global _CJK_FONT_PATH
    if _CJK_FONT_PATH is None or not os.path.exists(_CJK_FONT_PATH):
        path = Path(tempfile.gettempdir()) / "openpdfpad_droid_sans_fallback.ttf"
        path.write_bytes(fitz.Font("china-s").buffer)
        _CJK_FONT_PATH = str(path)
    return _CJK_FONT_PATH


def _insert_mixed_text(
    page: fitz.Page,
    x: float,
    baseline: float,
    text: str,
    font_size: float = DEFAULT_FONT_SIZE,
    color: tuple[float, float, float] = DEFAULT_TEXT_COLOR,
) -> float:
    """按中英文分段插入文字（中文用 china-s，西文用 helv），返回结束 x 坐标。"""
    runs: list[tuple[str, bool]] = []
    buf = ""
    cjk: bool | None = None
    for ch in text:
        is_cjk = ord(ch) > 127
        if buf and is_cjk != cjk:
            runs.append((buf, bool(cjk)))
            buf = ""
        buf += ch
        cjk = is_cjk
    if buf:
        runs.append((buf, bool(cjk)))
    for run, is_cjk in runs:
        fontname = "china-s" if is_cjk else "helv"
        page.insert_text(
            (x, baseline), run, fontsize=font_size, fontname=fontname, color=color
        )
        x += fitz.get_text_length(run, fontname=fontname, fontsize=font_size)
    return x


def _insert_text(
    page: fitz.Page,
    x: float,
    y: float,
    text: str,
    font_size: float = DEFAULT_FONT_SIZE,
    color: tuple[float, float, float] = DEFAULT_TEXT_COLOR,
) -> bool:
    """在页面坐标 (x, y) 作为上边界插入文字，返回是否完整容纳。"""
    if not text:
        return False
    lines = text.splitlines() or [""]
    longest = max(lines, key=len)
    est_width = sum(1.0 if ord(ch) > 127 else 0.56 for ch in longest)
    if x + est_width * font_size > page.rect.width - 4:
        return False
    if y + font_size * 1.45 * len(lines) > page.rect.height - 4:
        return False
    baseline = y + font_size * 1.12
    for i, line in enumerate(lines):
        _insert_mixed_text(page, x, baseline + i * font_size * 1.4, line, font_size, color)
    return True


class PdfDocument:
    """带撤销/重做能力的 PDF 文档封装。"""

    def __init__(self) -> None:
        self._doc: fitz.Document | None = None
        self.path: str | None = None
        self.dirty: bool = False
        self._undo_stack: list[bytes] = []
        self._redo_stack: list[bytes] = []
        self._cjk_font_xref: int | None = None
        self._cjk_font: fitz.Font | None = None
        self._matched_font_used: bool = False
        self._revision: int = 0
        self._layout_cache: dict[int, dict] = {}
        self._embedded_font_cache: dict[int, fitz.Font] = {}

    @property
    def revision(self) -> int:
        """文档内容版本号，供界面缓存渲染结果与文本框布局。"""
        return self._revision

    def _bump(self) -> None:
        self._revision += 1
        self._layout_cache.clear()

    # ---------- 生命周期 ----------

    def open(self, path: str | os.PathLike) -> None:
        doc = fitz.open(str(path))
        if doc.page_count == 0:
            doc.close()
            raise ValueError("PDF 文件没有任何页面")
        self._replace_doc(doc, str(path))

    def new(self, width: float = 595, height: float = 842) -> None:
        doc = fitz.open()
        doc.new_page(width=width, height=842 if height is None else height)
        self._replace_doc(doc, None)

    def close(self) -> None:
        if self._doc is not None:
            self._doc.close()
            self._doc = None
        self.path = None
        self.dirty = False
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._cjk_font_xref = None
        self._cjk_font = None
        self._matched_font_used = False
        self._bump()

    def _replace_doc(self, doc: fitz.Document, path: str | None) -> None:
        if self._doc is not None:
            self._doc.close()
        self._doc = doc
        self.path = path
        self.dirty = False
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._cjk_font_xref = None
        self._cjk_font = None
        self._matched_font_used = False
        self._bump()

    @property
    def doc(self) -> fitz.Document:
        if self._doc is None:
            raise RuntimeError("尚未打开 PDF 文档")
        return self._doc

    @property
    def page_count(self) -> int:
        return 0 if self._doc is None else self._doc.page_count

    def page(self, index: int) -> fitz.Page:
        return self.doc[index]

    def page_size(self, index: int) -> tuple[float, float]:
        rect = self.page(index).rect
        return rect.width, rect.height

    def page_text(self, index: int) -> str:
        return self.page(index).get_text()

    def render_pixmap(self, index: int, scale: float = 1.0) -> fitz.Pixmap:
        """按缩放系数渲染页面；scale=1.0 对应 72dpi（PDF 原始点位）。"""
        matrix = fitz.Matrix(scale, scale)
        return self.page(index).get_pixmap(matrix=matrix, alpha=False)

    def page_layout(self, index: int) -> dict:
        """一次解析页面的表单、填空线、文字行与可拖拽编辑框，并按文档版本缓存。"""
        cached = self._layout_cache.get(index)
        if cached is not None:
            return cached
        lines = self.text_lines(index)
        layout = {
            "widgets": self.widgets(index),
            "fill_lines": self.fill_lines(index),
            "text_lines": lines,
            "text_blocks": self._group_text_blocks(lines),
        }
        self._layout_cache[index] = layout
        return layout

    # ---------- 撤销 / 重做 ----------

    def _snapshot(self) -> bytes:
        # 不能用 garbage=3：整理 xref 会重编号，导致界面缓存的 widget xref 失效
        # deflate=True 会对嵌入的完整微软雅黑（约 18MB）重复压缩，单次编辑耗时近 1 秒；
        # deflate=False 仅 15ms，配合较小的撤销栈上限兼顾流畅度与内存
        return self.doc.tobytes(garbage=0, deflate=False)

    def _record_undo(self) -> None:
        self._undo_stack.append(self._snapshot())
        if len(self._undo_stack) > MAX_UNDO_STEPS:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    @property
    def can_undo(self) -> bool:
        return bool(self._undo_stack)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo_stack)

    def _restore(self, data: bytes) -> None:
        self._doc.close()
        self._doc = fitz.open(stream=data, filetype="pdf")
        self.dirty = True
        self._bump()
        self._cjk_font_xref = None
        self._matched_font_used = False
        self._bump()

    def undo(self) -> bool:
        if not self._undo_stack:
            return False
        self._redo_stack.append(self._snapshot())
        self._restore(self._undo_stack.pop())
        return True

    def redo(self) -> bool:
        if not self._redo_stack:
            return False
        self._undo_stack.append(self._snapshot())
        self._restore(self._redo_stack.pop())
        return True

    # ---------- 编辑操作 ----------

    def add_text(
        self,
        page_index: int,
        x: float,
        y: float,
        text: str,
        font_size: float = DEFAULT_FONT_SIZE,
        color: tuple[float, float, float] = DEFAULT_TEXT_COLOR,
    ) -> bool:
        self._record_undo()
        ok = _insert_text(self.page(page_index), x, y, text, font_size, color)
        self.dirty = True
        self._bump()
        return ok

    def add_highlight(
        self,
        page_index: int,
        rect: fitz.Rect,
        color: tuple[float, float, float] = DEFAULT_HIGHLIGHT_COLOR,
        opacity: float = 0.35,
    ) -> None:
        self._record_undo()
        page = self.page(page_index)  # 保持 Page 存活，避免批注失去页面绑定
        annot = page.add_highlight_annot(rect)
        annot.set_colors(stroke=color)
        annot.set_opacity(opacity)
        annot.update()
        self.dirty = True
        self._bump()

    def add_ink(
        self,
        page_index: int,
        points: list[fitz.Point],
        color: tuple[float, float, float] = DEFAULT_INK_COLOR,
        width: float = 2.0,
    ) -> None:
        if len(points) < 2:
            return
        self._record_undo()
        page = self.page(page_index)
        annot = page.add_ink_annot([[(p.x, p.y) for p in points]])
        annot.set_colors(stroke=color)
        annot.set_border(width=width)
        annot.update()
        self.dirty = True
        self._bump()

    def replace_text(
        self,
        page_index: int,
        rect: fitz.Rect,
        new_text: str,
        font_size: float = DEFAULT_FONT_SIZE,
        color: tuple[float, float, float] = DEFAULT_TEXT_COLOR,
    ) -> bool:
        """用白底覆盖选区并插入新文字（轻量替换，复杂排版请手动微调）。"""
        self._record_undo()
        page = self.page(page_index)
        page.add_redact_annot(rect, fill=(1, 1, 1))
        page.apply_redactions()
        ok = _insert_text(page, rect.x0, rect.y0 + 2, new_text, font_size, color)
        self.dirty = True
        self._bump()
        return ok

    # ---------- 表单字段 ----------

    def widgets(self, page_index: int) -> list[dict]:
        """返回页面表单字段信息，供界面填写。"""
        result = []
        for w in self.page(page_index).widgets() or []:
            result.append(
                {
                    "xref": w.xref,
                    "name": w.field_name,
                    "value": w.field_value,
                    "type": w.field_type_string,
                    "rect": tuple(w.rect),
                }
            )
        return result

    def fill_lines(self, page_index: int) -> list[dict]:
        """识别「标签：____」形式的下划线填空位（普通无表单字段的 PDF 也能填）。"""
        page = self.page(page_index)
        spans = []
        for block in page.get_text("dict")["blocks"]:
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    if span.get("text", "").strip():
                        spans.append(span)
        result = []
        for drawing in page.get_drawings():
            rect = drawing.get("rect")
            if rect is None or drawing.get("type") != "f":
                continue
            if drawing.get("fill") is None or drawing.get("color") is not None:
                continue
            if not (0.3 <= rect.height <= 3.0 and rect.width >= 40):
                continue
            for span in spans:
                label = span["text"].strip()
                x0, y0, x1, y1 = span["bbox"]
                if (
                    0 <= rect.x0 - x1 <= 16
                    and abs(y1 - rect.y0) <= 6
                    and label.endswith(("：", ":"))
                ):
                    result.append({"rect": tuple(rect), "label": label})
                    break
        return result

    def text_lines(self, page_index: int) -> list[dict]:
        """返回页面所有可编辑文字行（类似 Adobe「编辑 PDF」的可编辑文本框）。"""
        page = self.page(page_index)
        result = []
        for block in page.get_text("dict")["blocks"]:
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                raw_spans = line.get("spans", [])
                text = "".join(s.get("text", "") for s in raw_spans).strip()
                spans = [s for s in raw_spans if s.get("text", "").strip()]
                if not spans or not text:
                    continue
                first = spans[0]
                rect = fitz.Rect(line["bbox"]) + (-0.5, -0.3, 0.5, 0.3)
                rgb = first.get("color", 0)
                color = (
                    ((rgb >> 16) & 255) / 255.0,
                    ((rgb >> 8) & 255) / 255.0,
                    (rgb & 255) / 255.0,
                )
                result.append(
                    {
                        "rect": tuple(rect),
                        "bbox": tuple(line["bbox"]),
                        "text": text,
                        "raw_text": "".join(s.get("text", "") for s in raw_spans),
                        "origin": tuple(first["origin"]),
                        "font_size": float(first.get("size", DEFAULT_FONT_SIZE)),
                        "color": color,
                        "font_name": str(first.get("font", "")),
                        "bold": bool(int(first.get("flags", 0)) & 16),
                    }
                )
        return result

    @staticmethod
    def _char_records(page: fitz.Page) -> list[dict]:
        """展开页面所有字符、所属原生行与 span 基线，供逐字符精确擦除使用。"""
        chars: list[dict] = []
        line_no = 0
        for block in page.get_text("rawdict")["blocks"]:
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                line_no += 1
                for span in line.get("spans", []):
                    size = float(span.get("size", 9.0))
                    span_origin = tuple(float(v) for v in span.get("origin", (0.0, 0.0)))
                    for ch in span.get("chars", []):
                        bbox = fitz.Rect(ch["bbox"])
                        chars.append({
                            "bbox": bbox,
                            "cy": (bbox.y0 + bbox.y1) / 2,
                            "baseline": span_origin[1],
                            "span_origin": span_origin,
                            "size": size,
                            "line_id": line_no,
                        })
        return chars

    @classmethod
    def _line_erase_rects(
        cls,
        page: fitz.Page,
        rect: fitz.Rect,
        origin: tuple[float, float],
        font_size: float,
    ) -> list[fitz.Rect]:
        """逐字符生成擦除矩形，严格排除其他行的字符。

        表格行距很紧时（如「起点」与下一行「周六」的 bbox 重叠约 1pt），
        整行合并矩形会让 MuPDF 顺带删掉相邻行文字，表现为其他编辑栏突然变空。
        这里只取目标字符 bbox 与「目标基线带」的交集，并确保该交集不与任何
        非目标字符 bbox 相交，从而只删目标行字符。
        """
        chars = cls._char_records(page)
        band_y0 = origin[1] - max(font_size * 1.15, rect.height * 0.8)
        band_y1 = origin[1] + max(font_size * 0.25, 0.8)
        # 先用 span 基线精确定位目标所属的 PDF 原生行，避免把同一水平带上的
        # 其他列文字（如「北京」「24.7」）误当成目标行擦除
        target_lines = {
            ch["line_id"]
            for ch in chars
            if abs(ch["span_origin"][0] - origin[0]) <= 1.0
            and abs(ch["span_origin"][1] - origin[1]) <= 0.8
        }
        targets: list[dict] = []
        others: list[dict] = []
        for ch in chars:
            bbox = ch["bbox"]
            if (
                ch["line_id"] in target_lines
                and bbox.intersects(rect)
                and band_y0 <= ch["cy"] <= band_y1
            ):
                targets.append(ch)
            else:
                others.append(ch)
        if not targets:
            return [fitz.Rect(rect.x0, rect.y0 + 0.2, rect.x1, rect.y1 - 0.2)]

        erases: list[fitz.Rect] = []
        for ch in targets:
            r = fitz.Rect(ch["bbox"]) & fitz.Rect(
                ch["bbox"].x0, band_y0, ch["bbox"].x1, band_y1
            )
            # 裁掉所有非目标字符占据的 y 区间，避免 MuPDF 误删相邻行
            for other in others:
                ob = other["bbox"]
                if ob.x1 <= r.x0 or ob.x0 >= r.x1:
                    continue
                if ob.y0 <= r.y0 <= ob.y1:
                    r.y0 = min(r.y1, ob.y1 + 0.02)
                elif ob.y0 <= r.y1 <= ob.y1:
                    r.y1 = max(r.y0, ob.y0 - 0.02)
                elif r.y0 <= ob.y0 and ob.y1 <= r.y1:
                    # 非目标字符完全夹在目标字符中间，取上半或下半较宽的一块
                    if ob.y0 - r.y0 >= r.y1 - ob.y1:
                        r.y1 = ob.y0 - 0.02
                    else:
                        r.y0 = ob.y1 + 0.02
            if not r.is_empty and r.width > 0.15 and r.height > 0.15:
                erases.append(r)
        return erases

    def _safe_apply_redactions(
        self,
        page_index: int,
        erases: list[fitz.Rect],
        before_lines: list[dict],
        snapshot: bytes,
        allowed_origins: list[tuple[float, float]] | None = None,
    ) -> bool:
        """应用擦除并严格校验：只有目标行允许被删，其余行必须一字不少。"""
        page = self.page(page_index)
        for erase in erases:
            page.add_redact_annot(erase, fill=False)
        page.apply_redactions(images=0, graphics=0, text=0)
        after_lines = self.text_lines(page_index)
        after_keys = {
            (round(line["origin"][0], 1), round(line["origin"][1], 1), line["text"])
            for line in after_lines
        }
        allowed = allowed_origins or []
        # 擦除后目标行必须完全清空；若仍有残留字符，会出现「一个框拆成两个」
        for line in after_lines:
            if any(
                abs(line["origin"][1] - oy) <= 0.8
                and abs(line["origin"][0] - ox) <= 1.0
                for ox, oy in allowed
            ):
                self._restore(snapshot)
                return False
        for line in before_lines:
            key = (round(line["origin"][0], 1), round(line["origin"][1], 1), line["text"])
            if key in after_keys:
                continue
            # 仅允许 origin 与目标编辑行一致的行被替换，其他行一律回滚
            is_target = any(
                abs(line["origin"][1] - oy) <= 0.8
                and abs(line["origin"][0] - ox) <= 1.0
                for ox, oy in allowed
            )
            if not is_target:
                self._restore(snapshot)
                return False
        return True

    def _match_embedded_font(
        self, page: fitz.Page, font_name: str, text: str
    ) -> tuple[str, fitz.Font] | None:
        """优先复用页面原有嵌入字体，前提是它包含本次编辑所需的全部字形。

        这样修改前后的字形、字重、字宽与 ToUnicode 完全一致，不会出现
        「新文字与原 PDF 字体格格不入」的问题。
        """
        doc = self._doc
        if doc is None or not text:
            return None
        family = _normalize_basefont(font_name)
        candidates = [
            info for info in page.get_fonts(full=True)
            if info[1] in ("ttf", "otf", "ttc", "Type0") and info[4]
        ]
        candidates.sort(
            key=lambda f: (0 if family and family in _normalize_basefont(f[3]) else 1, f[0])
        )
        needed = [ord(ch) for ch in text if not ch.isspace()]
        for info in candidates[:8]:
            xref = int(info[0])
            cached = self._embedded_font_cache.get(xref)
            if cached is None:
                try:
                    _base, _ext, _type, buf = doc.extract_font(xref)
                    if not buf:
                        continue
                    ff = fitz.Font(fontbuffer=buf)
                except (OSError, RuntimeError, ValueError):
                    continue
                cached = ff
                if len(self._embedded_font_cache) > 8:
                    self._embedded_font_cache.clear()
                self._embedded_font_cache[xref] = cached
            if all(cached.has_glyph(cp) for cp in needed):
                return (info[4], cached)
        return None

    @staticmethod
    def _ensure_match_font(
        page: fitz.Page, font_key: str, fitz_font: fitz.Font
    ) -> str | None:
        """取得一个未被子集化的完整匹配字体资源名。

        保存时 `subset_fonts()` 会把嵌入字体缩减为已用字形，BaseFont 带上子集前缀。
        若继续复用同名资源，之后输入的新字符（例如「周五」的「五」）会缺字显示成方框。
        因此只在同名资源仍是完整字体且字体名一致时复用，否则分配新的资源名嵌入完整字体。
        """
        fonts = page.get_fonts(full=True)
        expected = fitz_font.name
        for font in fonts:
            base, ref = font[3], font[4]
            if ref.startswith(_MATCH_FONT_NAME) and "+" not in base and base == expected:
                return ref
        used = {f[4] for f in fonts}
        name = _MATCH_FONT_NAME
        suffix = 2
        while name in used:
            name = f"{_MATCH_FONT_NAME}_{suffix}"
            suffix += 1
        try:
            if "#face=" in font_key:
                path_text, face_text = font_key.rsplit("#face=", 1)
                buffer = _extract_ttc_face(Path(path_text), int(face_text))
                if buffer is None:
                    return None
                page.insert_font(fontname=name, fontbuffer=buffer)
            else:
                page.insert_font(fontname=name, fontfile=font_key)
        except (OSError, RuntimeError, ValueError):
            return None
        return name

    def replace_text_line(
        self,
        page_index: int,
        rect: fitz.Rect,
        origin: tuple[float, float],
        new_text: str,
        font_size: float = DEFAULT_FONT_SIZE,
        color: tuple[float, float, float] = DEFAULT_TEXT_COLOR,
        align: int = 0,
        font_name: str | None = None,
        bold: bool = False,
    ) -> bool:
        """擦除指定文字行并原位重绘，保留下划线、表格线与相邻行文字。

        优先用与原文字同源的完整字体（如 Microsoft YaHei）重绘，保证字形、
        字重、字宽与未修改行完全一致，看不出编辑痕迹。
        """
        self._record_undo()
        snapshot = self._undo_stack[-1]
        page = self.page(page_index)
        before_lines = self.text_lines(page_index)
        erases = self._line_erase_rects(page, rect, origin, font_size)
        if not self._safe_apply_redactions(
            page_index, erases, before_lines, snapshot,
            allowed_origins=[(round(origin[0], 1), round(origin[1], 1))],
        ):
            # 校验失败已整份回滚，不能再插入新文字，否则会破坏原文
            return False
        text = new_text.strip()
        if text:
            embedded = self._match_embedded_font(page, font_name or "", text)
            matched = _match_system_font(font_name or "", bold)
            if embedded is not None:
                resource, fitz_font = embedded
            elif matched is not None and all(
                matched[1].has_glyph(ord(ch)) for ch in text
            ):
                font_key, fitz_font = matched
                resource = self._ensure_match_font(page, font_key, fitz_font)
            else:
                resource = None
            if resource is not None:
                total = fitz_font.text_length(text, fontsize=font_size)
                x = origin[0]
                if align == 1:  # 居中
                    x = rect.x0 + max(0.0, (rect.width - total) / 2)
                elif align == 2:  # 右对齐
                    x = rect.x1 - total
                page.insert_text(
                    (x, origin[1]), text, fontsize=font_size,
                    fontname=resource, color=color,
                )
                self._matched_font_used = True
                self._normalize_match_tounicode(self._doc)
            else:
                total = sum(
                    fitz.get_text_length(
                        ch,
                        fontname="china-s" if ord(ch) > 127 else "helv",
                        fontsize=font_size,
                    )
                    for ch in text
                )
                x = origin[0]
                if align == 1:  # 居中
                    x = rect.x0 + max(0.0, (rect.width - total) / 2)
                elif align == 2:  # 右对齐
                    x = rect.x1 - total
                _insert_mixed_text(page, x, origin[1], text, font_size, color)
        self.dirty = True
        self._bump()
        return True

    def text_blocks(self, page_index: int) -> list[dict]:
        """把上下紧密堆叠、水平对齐的文字行合并为 Adobe 式可拖拽编辑框。"""
        return self._group_text_blocks(self.text_lines(page_index))

    def table_cells(self, page_index: int) -> list[fitz.Rect]:
        """从页面矢量横线/竖线识别表格单元格，用于把编辑文字限制在单元格内。"""
        cached = self._layout_cache.get(page_index)
        if cached is not None and "cells" in cached:
            return cached["cells"]
        page = self.page(page_index)
        hlines: list[tuple[float, float, float]] = []
        vlines: list[tuple[float, float, float]] = []
        for drawing in page.get_drawings():
            rect = drawing.get("rect")
            if rect is None:
                continue
            if rect.width <= 2.0 and rect.height >= 18:
                vlines.append(((rect.x0 + rect.x1) / 2, rect.y0, rect.y1))
            if rect.height <= 2.0 and rect.width >= 18:
                hlines.append(((rect.y0 + rect.y1) / 2, rect.x0, rect.x1))

        def cluster(values: list[float], tol: float = 1.5) -> list[float]:
            out: list[float] = []
            for v in sorted(values):
                if out and v - out[-1] <= tol:
                    continue
                out.append(v)
            return out

        # 表格常按单元格逐段绘制边框，因此按 y 聚类同一行的所有横线段；
        # 一条真正的表格横线由 >=3 个共线段组成且横向跨度足够大。
        y_groups: dict[float, list[tuple[float, float]]] = {}
        for y, x0, x1 in hlines:
            key = next((k for k in y_groups if abs(k - y) <= 1.5), round(y, 1))
            y_groups.setdefault(key, []).append((x0, x1))
        row_ys = sorted(
            y for y, segs in y_groups.items()
            if len(segs) >= 3 and (max(x1 for _, x1 in segs) - min(x0 for x0, _ in segs)) >= 60
        )
        # 列边界：同一 x 上出现 >=2 段竖线（跨多行单元格边框）
        x_groups: dict[float, list[tuple[float, float]]] = {}
        for x, y0, y1 in vlines:
            key = next((k for k in x_groups if abs(k - x) <= 1.5), round(x, 1))
            x_groups.setdefault(key, []).append((y0, y1))
        col_xs = sorted(x for x, segs in x_groups.items() if len(segs) >= 2)

        # 合并每条列线上首尾相接的竖线段，得到连续跨度
        spans: dict[float, list[tuple[float, float]]] = {}
        for x, segs in x_groups.items():
            merged: list[tuple[float, float]] = []
            for a, b in sorted(segs):
                if merged and a <= merged[-1][1] + 1.5:
                    merged[-1] = (merged[-1][0], max(merged[-1][1], b))
                else:
                    merged.append((a, b))
            spans[x] = merged
        # 只保留被至少 3 条列线贯穿的连续行带，排除页眉下划线等孤立线条
        ys_sorted: list[float] = []
        if len(row_ys) >= 3 and len(col_xs) >= 3:
            band_start = row_ys[0]
            for y in row_ys[1:]:
                crossed = sum(
                    1 for x in col_xs
                    if any(a <= band_start + 1 and b >= y - 1 for a, b in spans[x])
                )
                if crossed >= 3:
                    if not ys_sorted:
                        ys_sorted.append(band_start)
                    ys_sorted.append(y)
                else:
                    band_start = y
                    ys_sorted = []
        if len(ys_sorted) < 2:
            cells: list[fitz.Rect] = []
            if self._layout_cache.get(page_index) is None:
                self._layout_cache[page_index] = {}
            self._layout_cache[page_index]["cells"] = cells
            return cells
        y0, y1 = ys_sorted[0], ys_sorted[-1]
        xs_sorted = cluster(
            [x for x in col_xs if any(a <= y1 and b >= y0 for a, b in x_groups[x])]
        )
        cells: list[fitz.Rect] = []
        for i in range(len(xs_sorted) - 1):
            for j in range(len(ys_sorted) - 1):
                cell = fitz.Rect(
                    xs_sorted[i], ys_sorted[j], xs_sorted[i + 1], ys_sorted[j + 1]
                )
                if cell.width >= 12 and cell.height >= 6:
                    cells.append(cell)
        if self._layout_cache.get(page_index) is None:
            self._layout_cache[page_index] = {}
        self._layout_cache[page_index]["cells"] = cells
        return cells

    def cell_for_rect(self, page_index: int, rect: fitz.Rect) -> fitz.Rect | None:
        """返回包含给定文字框中心的表格单元格；找不到时返回最小相交单元格。"""
        center = fitz.Point((rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2)
        cells = self.table_cells(page_index)
        for cell in cells:
            if cell.contains(center):
                return cell
        overlaps = [c for c in cells if c.intersects(rect)]
        if overlaps:
            return min(overlaps, key=lambda c: c.get_area())
        return None

    @staticmethod
    def _wrap_text(
        text: str,
        max_width: float,
        font_size: float,
        fitz_font: fitz.Font | None = None,
    ) -> list[str]:
        """按可用宽度逐字换行，尽量在空格/标点处断行，保证不溢出表格列。"""
        max_width = max(8.0, max_width)

        def width(segment: str) -> float:
            if fitz_font is not None:
                return float(fitz_font.text_length(segment, fontsize=font_size))
            return sum(
                fitz.get_text_length(
                    ch,
                    fontname="china-s" if ord(ch) > 127 else "helv",
                    fontsize=font_size,
                )
                for ch in segment
            )

        result: list[str] = []
        for paragraph in text.splitlines() or [""]:
            current = ""
            for ch in paragraph:
                trial = current + ch
                if current and width(trial) > max_width:
                    result.append(current.rstrip())
                    current = "" if ch.isspace() else ch
                else:
                    current = trial
            result.append(current.rstrip())
        return result or [""]

    def replace_text_block(
        self,
        page_index: int,
        lines: list[dict],
        new_text: str,
        wrap_width: float | None = None,
        line_height: float | None = None,
        start_x: float | None = None,
        font_name: str | None = None,
        bold: bool = False,
    ) -> bool:
        """替换整个编辑框（可含多行），按框宽/单元格宽度自动换行重绘。

        保留原字体、字号、颜色与基线；擦除时逐行逐字符精确处理，任何误删
        其他行的情况都会被校验回滚。
        """
        if not lines:
            return False
        self._record_undo()
        snapshot = self._undo_stack[-1]
        page = self.page(page_index)
        before_lines = self.text_lines(page_index)
        erases: list[fitz.Rect] = []
        for line in lines:
            erases.extend(
                self._line_erase_rects(
                    page, fitz.Rect(line["bbox"]), line["origin"], line["font_size"]
                )
            )
        allowed = [
            (round(line["origin"][0], 1), round(line["origin"][1], 1))
            for line in lines
        ]
        if not self._safe_apply_redactions(
            page_index, erases, before_lines, snapshot, allowed_origins=allowed
        ):
            return False

        first = lines[0]
        font_size = float(first.get("font_size", DEFAULT_FONT_SIZE))
        color = first.get("color", DEFAULT_TEXT_COLOR)
        origin = first["origin"]
        x = origin[0] if start_x is None else start_x
        if wrap_width is None:
            block_rect = fitz.Rect(
                min(line["bbox"][0] for line in lines),
                min(line["bbox"][1] for line in lines),
                max(line["bbox"][2] for line in lines),
                max(line["bbox"][3] for line in lines),
            )
            cell = self.cell_for_rect(page_index, block_rect)
            if cell is not None:
                x = max(cell.x0 + 2, min(x, cell.x1 - 20))
                wrap_width = cell.x1 - 2 - x
            else:
                wrap_width = max(block_rect.width + 8, 40)
        if line_height is None:
            if len(lines) >= 2:
                line_height = abs(lines[1]["origin"][1] - lines[0]["origin"][1])
            else:
                line_height = font_size * 1.30
            line_height = max(line_height, font_size * 1.15)

        text = new_text.strip()
        if not text:
            self.dirty = True
            self._bump()
            return True

        original_font = font_name or first.get("font_name", "")
        embedded = self._match_embedded_font(page, original_font, text)
        matched = _match_system_font(original_font, bold)
        use_match = matched is not None and all(
            matched[1].has_glyph(ord(ch)) for ch in text if not ch.isspace()
        )
        fitz_font = embedded[1] if embedded is not None else (matched[1] if use_match else None)
        wrapped = self._wrap_text(text, wrap_width, font_size, fitz_font)
        if embedded is not None:
            # 直接复用页面已有字体资源，字形/字重/编码与原文件完全一致
            resource = embedded[0]
        elif use_match:
            assert matched is not None
            font_key, fitz_font = matched
            resource = self._ensure_match_font(page, font_key, fitz_font)
        else:
            resource = None
        for i, row in enumerate(wrapped):
            baseline = origin[1] + i * line_height
            if resource is not None:
                page.insert_text(
                    (x, baseline), row, fontsize=font_size,
                    fontname=resource, color=color,
                )
            else:
                _insert_mixed_text(page, x, baseline, row, font_size, color)
        if resource is not None:
            self._matched_font_used = True
            self._normalize_match_tounicode(self._doc)
        self.dirty = True
        self._bump()
        return True

    @staticmethod
    def _group_text_blocks(lines: list[dict]) -> list[dict]:
        """合并紧密堆叠的行，并剔除同位置重叠的重复行（避免一个位置出现两个编辑框）。"""
        if not lines:
            return []
        # 去重：文本相同且包围盒高度重叠 > 65% 的行只保留一条
        unique: list[dict] = []
        for line in lines:
            bbox = fitz.Rect(line["bbox"])
            duplicate = False
            for kept in unique:
                if kept["text"] != line["text"]:
                    continue
                kb = fitz.Rect(kept["bbox"])
                inter = bbox & kb
                if not inter.is_empty and inter.get_area() >= 0.65 * min(
                    bbox.get_area(), kb.get_area()
                ):
                    duplicate = True
                    break
            if not duplicate:
                unique.append(line)
        lines = unique
        used = [False] * len(lines)
        blocks: list[dict] = []
        for i, line in enumerate(lines):
            if used[i]:
                continue
            used[i] = True
            group = [line]
            anchor = line
            changed = True
            while changed and len(group) < 3:
                changed = False
                for j, cand in enumerate(lines):
                    if used[j]:
                        continue
                    cx0, cy0, cx1, cy1 = cand["rect"]
                    cw = max(1.0, cx1 - cx0)
                    ccenter = (cx0 + cx1) / 2
                    for member in group:
                        gx0, gy0, gx1, gy1 = member["rect"]
                        gw = max(1.0, gx1 - gx0)
                        gcenter = (gx0 + gx1) / 2
                        v_gap = min(abs(cy0 - gy1), abs(gy0 - cy1))
                        h_overlap = max(0.0, min(cx1, gx1) - max(cx0, gx0))
                        # 必须上下紧邻且水平方向高度重叠；不同列的同行文字不合并
                        if (
                            v_gap <= max(1.0, (cy1 - cy0), (gy1 - gy0)) * 0.35
                            and h_overlap >= 0.6 * min(cw, gw)
                            and abs(ccenter - gcenter) <= 0.45 * min(cw, gw)
                        ):
                            used[j] = True
                            group.append(cand)
                            changed = True
                            break
                    if changed:
                        break
            group.sort(key=lambda l: l["origin"][1])
            rect = fitz.Rect(
                min(l["rect"][0] for l in group) - 0.8,
                min(l["rect"][1] for l in group) - 0.5,
                max(l["rect"][2] for l in group) + 0.8,
                max(l["rect"][3] for l in group) + 0.5,
            )
            blocks.append(
                {
                    "rect": tuple(rect),
                    "origin": anchor["origin"],
                    "lines": group,
                    "text": "\n".join(l["text"] for l in group),
                }
            )
        return blocks

    def _insert_line_text(
        self,
        page: fitz.Page,
        line: dict,
        dx: float = 0.0,
        dy: float = 0.0,
        text: str | None = None,
    ) -> None:
        """用与原行同源的完整字体在指定偏移处重绘一行文字。"""
        content = line["raw_text"] if text is None else text
        if not content.strip():
            return
        size = line["font_size"]
        color = line["color"]
        origin = (line["origin"][0] + dx, line["origin"][1] + dy)
        matched = _match_system_font(line.get("font_name", ""), line.get("bold", False))
        if matched is not None and all(matched[1].has_glyph(ord(ch)) for ch in content):
            font_path, fitz_font = matched
            resource = self._ensure_match_font(page, font_path, fitz_font)
        else:
            resource = None
        if resource is not None:
            page.insert_text(
                origin, content, fontsize=size, fontname=resource, color=color
            )
            self._matched_font_used = True
            self._normalize_match_tounicode(self._doc)
        else:
            _insert_mixed_text(page, origin[0], origin[1], content, size, color)

    def move_text_lines(
        self, page_index: int, lines: list[dict], dx: float, dy: float
    ) -> bool:
        """将若干文字行整体平移 (dx, dy)，保留原字体、字号与颜色。"""
        if not lines or (abs(dx) < 0.01 and abs(dy) < 0.01):
            return False
        self._record_undo()
        snapshot = self._undo_stack[-1]
        page = self.page(page_index)
        before_lines = self.text_lines(page_index)
        erases: list[fitz.Rect] = []
        for line in lines:
            erases.extend(
                self._line_erase_rects(
                    page, fitz.Rect(line["bbox"]), line["origin"], line["font_size"]
                )
            )
        allowed = [
            (round(line["origin"][0], 1), round(line["origin"][1], 1))
            for line in lines
        ]
        if not self._safe_apply_redactions(
            page_index, erases, before_lines, snapshot, allowed_origins=allowed
        ):
            return False
        page = self.page(page_index)
        for line in lines:
            self._insert_line_text(page, line, dx, dy)
        self.dirty = True
        self._bump()
        return True

    def move_widget(self, page_index: int, xref: int, dx: float, dy: float) -> bool:
        """平移 AcroForm 表单字段。"""
        if abs(dx) < 0.01 and abs(dy) < 0.01:
            return False
        self._record_undo()
        page = self.page(page_index)
        for widget in page.widgets() or []:
            if widget.xref == xref:
                widget.rect += (dx, dy)
                widget.update()
                self.dirty = True
                self._bump()
                return True
        return False

    def _prepare_cjk_font(self, page: fitz.Page) -> tuple[str, int]:
        """在文档中嵌入一次全角中文字体，供表单字段外观流使用。"""
        if self._cjk_font_xref is None:
            font = fitz.Font("china-s")
            self._cjk_font_xref = page.insert_font(
                fontname=_CJK_FONT_NAME, fontfile=_cjk_ttf_path()
            )
            self._cjk_font = font
        return _CJK_FONT_NAME, self._cjk_font_xref

    def _patch_widget_cjk(self, widget: fitz.Widget, text: str) -> None:
        """PyMuPDF 默认用 /Mincho 写表单外观，简体中文会缺字；改为嵌入字体的 CID 编码。"""
        if not text or all(ord(ch) < 128 for ch in text):
            return
        font = self._cjk_font or fitz.Font("china-s")
        page = widget.parent
        if page is None:
            return
        font_name, font_xref = self._prepare_cjk_font(page)
        ap_key = self.doc.xref_get_key(widget.xref, "AP/N")
        if ap_key[0] != "xref":
            return
        ap_xref = int(ap_key[1].split()[0])
        self.doc.xref_set_key(
            ap_xref, "Resources/Font/" + font_name, f"{font_xref} 0 R"
        )
        # 不同 PyMuPDF 版本的中文字体别名不同：2.x 用 /Mincho，1.28 用 /Song
        legacy_fonts = ("Mincho", "Song", "Heiti", "Gothic", "ChinaS")
        for legacy in legacy_fonts:
            if self.doc.xref_get_key(ap_xref, "Resources/Font/" + legacy)[0] != "null":
                self.doc.xref_set_key(ap_xref, "Resources/Font/" + legacy, "null")

        # Identity-H 字体以 2 字节 CID（此处等于 GID）寻址，而非 UTF-16  Unicode
        cid_hex = "".join(
            f"{font.has_glyph(ord(ch)):04x}" if ord(ch) > 127 else f"{font.has_glyph(ord(ch)):04x}"
            for ch in text
        )
        stream = self.doc.xref_stream(ap_xref)
        for legacy in legacy_fonts:
            stream = stream.replace(f"/{legacy} ".encode("ascii"), f"/{font_name} ".encode("ascii"))
        stream = re.sub(rb"<[0-9A-Fa-f]+>", f"<{cid_hex}>".encode("ascii"), stream)
        self.doc.update_stream(ap_xref, stream)

        size = widget.text_fontsize or DEFAULT_FONT_SIZE
        color = widget.text_color or DEFAULT_TEXT_COLOR
        if len(color) == 3:
            rgb = " ".join(f"{c:g}" for c in color) + " rg"
        elif len(color) == 1:
            rgb = f"{color[0]:g} g"
        else:
            rgb = "0 0 0 rg"
        self.doc.xref_set_key(
            widget.xref, "DA", f"({rgb} /{font_name} {size:g} Tf)"
        )

    def fill_widget(self, page_index: int, xref: int, value: object) -> bool:
        self._record_undo()
        page = self.page(page_index)
        for w in page.widgets() or []:
            if w.xref == xref:
                if w.field_type == fitz.PDF_WIDGET_TYPE_CHECKBOX:
                    checked = str(value).lower() in ("true", "1", "yes", "是")
                    w.field_value = checked
                    w.update()
                else:
                    text = str(value)
                    w.field_value = text
                    w.update()
                    # 保持 widget 引用存活，供外观流替换使用
                    self._patch_widget_cjk(w, text)
                self.dirty = True
                self._bump()
                return True
        return False

    # ---------- 页面操作 ----------

    def delete_page(self, index: int) -> None:
        if self.page_count <= 1:
            raise ValueError("至少保留一页")
        self._record_undo()
        self.doc.delete_page(index)
        self.dirty = True
        self._bump()

    def insert_blank_page(self, index: int) -> None:
        ref = self.page(index)
        self._record_undo()
        self.doc.new_page(pno=index, width=ref.rect.width, height=ref.rect.height)
        self.dirty = True
        self._bump()

    def rotate_page(self, index: int, degrees: int = 90) -> None:
        self._record_undo()
        page = self.page(index)
        page.set_rotation((page.rotation + degrees) % 360)
        self.dirty = True
        self._bump()

    # ---------- 保存 ----------

    @staticmethod
    def _normalize_match_tounicode(doc: fitz.Document) -> None:
        """微软雅黑空格与不换行空格共用字形；修正 ToUnicode，使提取文本仍是普通空格。"""
        for page_no in range(doc.page_count):
            page = doc[page_no]
            for font_info in page.get_fonts(full=True):
                _xref, ref = font_info[0], font_info[4]
                if not ref.startswith(_MATCH_FONT_NAME):
                    continue
                tu_key = doc.xref_get_key(_xref, "ToUnicode")
                if tu_key[0] != "xref":
                    continue
                tu_xref = int(tu_key[1].split()[0])
                stream = doc.xref_stream(tu_xref)
                fixed = re.sub(
                    rb"(<[0-9A-Fa-f]{4}> <[0-9A-Fa-f]{4}> )<00a0>",
                    rb"\g<1><0020>",
                    stream,
                )
                if fixed != stream:
                    doc.update_stream(tu_xref, fixed)

    def save_as(self, path: str | os.PathLike) -> None:
        target = Path(path)
        if target.suffix.lower() != ".pdf":
            target = target.with_suffix(".pdf")
        snapshot = self._snapshot()
        # 在副本上做字体子集化，输出体积可控且不影响继续编辑
        clone = fitz.open(stream=snapshot, filetype="pdf")
        try:
            if self._cjk_font_xref is not None or self._matched_font_used:
                clone.subset_fonts()
            if self._matched_font_used:
                self._normalize_match_tounicode(clone)
            payload = clone.tobytes(garbage=3, deflate=True)
        finally:
            clone.close()

        # Windows 上 fitz.open(文件路径) 会持续持有文件句柄；若不先关闭，
        # os.replace 覆盖原文件会报 [WinError 5] 拒绝访问。
        if self._doc is not None:
            self._doc.close()
            self._doc = None
        tmp: Path | None = None
        try:
            if target.exists() and not os.access(target, os.W_OK):
                try:
                    os.chmod(target, 0o666)
                except OSError:
                    pass
            if self.path and target.resolve() == Path(self.path).resolve():
                tmp = target.with_name(target.name + ".tmp")
                tmp.write_bytes(payload)
                os.replace(tmp, target)
                tmp = None
            else:
                target.write_bytes(payload)
        except OSError as exc:
            raise OSError(
                f"无法写入 {target}（文件可能被其他程序占用或只读）。"
                "请关闭占用该 PDF 的程序，或使用「另存为」保存到其他位置。"
            ) from exc
        finally:
            if tmp is not None:
                try:
                    tmp.unlink()
                except OSError:
                    pass
            # 始终以内存流恢复文档，保证保存后还能继续编辑、撤销
            self._doc = fitz.open(stream=snapshot, filetype="pdf")
        self.path = str(target)
        self.dirty = False
