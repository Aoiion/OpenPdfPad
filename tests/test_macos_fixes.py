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


def test_macos_installer_has_pkg_and_applications_link(tmp_path):
    """DMG 必须同时提供 .pkg 双击安装与 Applications 拖放目标，且附中文说明。"""
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    import build_macos

    bundle = tmp_path / "src" / "OpenPdfPad.app"
    bundle.mkdir(parents=True)
    (bundle / "Contents").mkdir()
    pkg = tmp_path / "OpenPdfPad.pkg"
    pkg.write_bytes(b"pkg")
    stage = build_macos.prepare_dmg_stage(tmp_path / "stage", pkg, bundle)
    assert (stage / "OpenPdfPad.app" / "Contents").is_dir()
    assert (stage / "OpenPdfPad.pkg").is_file()
    assert (stage / "Applications").is_symlink()
    assert os.readlink(stage / "Applications") == "/Applications"
    readme = (stage / "安装说明.txt").read_text(encoding="utf-8")
    assert "双击 OpenPdfPad.pkg" in readme
    assert "Applications" in readme
    assert "xattr -dr com.apple.quarantine" in readme
    import importlib.util

    spec = importlib.util.spec_from_file_location("oppdf_release", ROOT / "scripts" / "release.py")
    assert spec is not None and spec.loader is not None
    release_script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(release_script)
    assert "OpenPdfPad.pkg" in release_script.PLATFORM_ASSETS["macos"]
    assert "OpenPdfPad.dmg" in release_script.PLATFORM_ASSETS["macos"]


def test_macos_pkg_payload_keeps_app_extension(tmp_path):
    """pkg 根目录必须安装 OpenPdfPad.app，不能装成无 .app 后缀的普通文件夹。"""
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    import build_macos

    bundle = tmp_path / "src" / "OpenPdfPad.app"
    (bundle / "Contents").mkdir(parents=True)
    (bundle / "Contents" / "Info.plist").write_text("ok", encoding="utf-8")
    root = tmp_path / "payload"
    target = build_macos.prepare_pkg_root(root, bundle)
    assert target.name == "OpenPdfPad.app"
    assert (root / "OpenPdfPad.app" / "Contents" / "Info.plist").is_file()
    assert not (root / "OpenPdfPad").exists()


def test_overlay_uses_logical_coords_and_clean_default(qapp):
    """Retina 下叠加层不能重复乘 DPR，否则框线放大错位并溢出页面；默认只显示悬停/选中框。"""
    import inspect

    from app.canvas import PdfCanvas

    canvas = PdfCanvas()
    assert canvas._show_boxes is False
    source = inspect.getsource(PdfCanvas.paintEvent)
    assert "setTransform" not in source, "Qt 已自动按 DPR 缩放，不可再乘设备像素比"
    assert "translate(-x" not in source, "叠加层坐标已含 origin，不可再次平移"
    assert "setClipRect" in source, "叠加层必须裁剪在页面范围内"


@pytest.mark.skipif(os.sys.platform != "darwin", reason="pkgbuild 仅 macOS 可用")
def test_macos_pkg_postinstall_fixes_bundle_relocation(tmp_path, monkeypatch):
    """pkg 必须带 postinstall 兜底：Installer 重定向后仍把应用纠正到 /Applications。"""
    import subprocess
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    import build_macos

    bundle = tmp_path / "src" / "OpenPdfPad.app"
    (bundle / "Contents" / "MacOS").mkdir(parents=True)
    (bundle / "Contents" / "Info.plist").write_bytes(b"plist")
    (bundle / "Contents" / "MacOS" / "OpenPdfPad").write_bytes(b"bin")
    pkg = tmp_path / "OpenPdfPad.pkg"
    monkeypatch.setattr(build_macos, "APP_BUNDLE", bundle)
    monkeypatch.setattr(build_macos, "PKG_PATH", pkg)
    build_macos.build_pkg("0.5.3", "-")

    payload = subprocess.run(["pkgutil", "--payload-files", str(pkg)], capture_output=True, text=True, check=True).stdout
    assert "./OpenPdfPad.app/Contents/MacOS/OpenPdfPad" in payload
    expanded = tmp_path / "expanded"
    subprocess.run(["pkgutil", "--expand", str(pkg), str(expanded)], check=True)
    scripts = list(expanded.rglob("postinstall"))
    assert scripts, "pkg 必须包含 postinstall 脚本"
    text = scripts[0].read_text(encoding="utf-8")
    assert "/Applications/OpenPdfPad.app" in text
    assert "ditto" in text
    assert "lsregister" in text

