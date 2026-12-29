"""把 assets/app_icon.svg 渲染为 macOS 多尺寸 ICNS 图标与 PNG 预览。"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from io import BytesIO
from pathlib import Path

import pymupdf as fitz
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
ICONSET_ENTRIES = (
    ("icon_16x16.png", 16),
    ("icon_16x16@2x.png", 32),
    ("icon_32x32.png", 32),
    ("icon_32x32@2x.png", 64),
    ("icon_128x128.png", 128),
    ("icon_128x128@2x.png", 256),
    ("icon_256x256.png", 256),
    ("icon_256x256@2x.png", 512),
    ("icon_512x512.png", 512),
    ("icon_512x512@2x.png", 1024),
)


def render(size: int) -> Image.Image:
    svg = (ASSETS / "app_icon.svg").read_bytes()
    doc = fitz.open(stream=svg, filetype="svg")
    try:
        supersample = 4 if size <= 128 else 2 if size <= 512 else 1
        scale = (size * supersample) / 1024.0
        pix = doc[0].get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=True)
        img = Image.open(BytesIO(pix.tobytes("png"))).convert("RGBA")
        return img.resize((size, size), Image.Resampling.LANCZOS)
    finally:
        doc.close()


def main() -> int:
    if not shutil.which("iconutil"):
        print("错误：iconutil 仅在 macOS 可用")
        return 1
    with tempfile.TemporaryDirectory(prefix="openpdfpad_icon_") as tmp:
        iconset = Path(tmp) / "app_icon.iconset"
        iconset.mkdir()
        for filename, size in ICONSET_ENTRIES:
            render(size).save(iconset / filename)
        subprocess.run(
            ["iconutil", "-c", "icns", str(iconset), "-o", str(ASSETS / "app_icon.icns")],
            check=True,
        )
    render(256).save(ASSETS / "app_icon.png")
    print("generated:", ASSETS / "app_icon.icns", ASSETS / "app_icon.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
