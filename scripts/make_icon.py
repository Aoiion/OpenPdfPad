"""把 assets/app_icon.svg 渲染为 Windows 多尺寸 ICO 与 PNG 预览。"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import pymupdf as fitz
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)


def render(size: int) -> Image.Image:
    svg = (ASSETS / "app_icon.svg").read_bytes()
    doc = fitz.open(stream=svg, filetype="svg")
    try:
        # 按 4 倍超采样渲染（SVG 画布为 1024x1024），再 Lanczos 缩小
        scale = (size * 4) / 1024.0
        pix = doc[0].get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=True)
        img = Image.open(BytesIO(pix.tobytes("png"))).convert("RGBA")
        return img.resize((size, size), Image.Resampling.LANCZOS)
    finally:
        doc.close()


def main() -> None:
    images = [render(s) for s in SIZES]
    images[-1].save(ASSETS / "app_icon.png")
    images[-1].save(
        ASSETS / "app_icon.ico",
        format="ICO",
        sizes=[(s, s) for s in SIZES],
    )
    print("generated:", ASSETS / "app_icon.ico", ASSETS / "app_icon.png")


if __name__ == "__main__":
    main()
