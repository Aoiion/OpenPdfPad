"""macOS 迭代回归：默认另存为、中文翻译、字体复用与安装包资源。"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf as fitz
import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication, QFileDialog

from app.i18n import install_chinese_translator
from app.main_window import MainWindow
from app.pdf_document import PdfDocument

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "trip_fixture.pdf"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_chinese_translator_loaded(qapp):
    install_chinese_translator(qapp)
    assert QCoreApplication.translate("QFileDialog", "Open") == "打开"
    assert QCoreApplication.translate("QPlatformTheme", "Cancel") == "取消"
    assert QCoreApplication.translate("QFileDialog", "New Folder") == "新建文件夹"


def test_save_never_modifies_original(qapp, tmp_path, monkeypatch):
    if not FIXTURE.is_file():
        import subprocess
        import sys

        subprocess.run([sys.executable, str(ROOT / "scripts" / "make_test_fixture.py")], check=True, cwd=ROOT)
    original = tmp_path / "原始行程单.pdf"
    shutil.copy2(FIXTURE, original)
    before = original.read_bytes()

    window = MainWindow()
    window.open_file(str(original))
    target = tmp_path / "另存副本.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(target), ""))
    window.canvas.set_document(window.document, 0)
    # 触发一次编辑后再保存
    window.document.add_text(0, 100, 200, "测试", 10, (0, 0, 0))
    window.save()
    assert target.is_file()
    assert original.read_bytes() == before, "原文件必须保持字节级不变"
    assert window._original_path == str(original.resolve())
    assert window._saved_copy_path == str(target.resolve())
    window.close()


def test_edit_reuses_original_embedded_font(qapp):
    """修改文字必须复用原 PDF 已嵌入字体，而不是新增视觉不一致的匹配字体。"""
    if not FIXTURE.is_file():
        import subprocess
        import sys

        subprocess.run([sys.executable, str(ROOT / "scripts" / "make_test_fixture.py")], check=True, cwd=ROOT)
    doc = PdfDocument()
    doc.open(FIXTURE)
    lines = doc.text_lines(0)
    target = next(line for line in lines if "10-10 21:43" in line["text"])
    font_before = target["font_name"]
    fonts_before = {f[4] for f in doc.page(0).get_fonts(full=True)}
    doc.replace_text_block(0, [target], "滴滴轻享", wrap_width=40)
    fonts_after = {f[4] for f in doc.page(0).get_fonts(full=True)}
    assert fonts_after == fonts_before, "不应新增额外字体资源"
    found = [line for line in doc.text_lines(0) if "滴滴轻享" in line["text"]]
    assert len(found) == 1
    assert found[0]["font_name"] == font_before
    doc.close()


def test_adhoc_codesign_omits_hardened_runtime():
    """ad-hoc 签名加 --options runtime 会让 PyInstaller 包内 libpython 无法加载。"""
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    import build_macos

    adhoc = build_macos.codesign_command(Path("OpenPdfPad.app"), "-")
    assert "--options" not in adhoc
    developer = build_macos.codesign_command(Path("OpenPdfPad.app"), "Developer ID Application: Test")
    assert "--options" in developer and "runtime" in developer
