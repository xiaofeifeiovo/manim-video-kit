# -*- coding: utf-8 -*-
"""Generate a crisp 1920x1080 PNG cover via SVG + rsvg-convert, plus mobile readability previews."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))
from config import OUT_DIR, TITLE  # noqa: E402


def render_cover(headline_top: str = "先配音", headline_bottom: str = "再动画 ?", formula: str = "√dₖ"):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">',
        "<defs>",
        '<pattern id="grid" width="72" height="72" patternUnits="userSpaceOnUse">',
        '<path d="M72 0H0V72" stroke="#748bad" stroke-width="1.8" fill="none" opacity=".12"/>',
        "</pattern>",
        '<radialGradient id="glow"><stop stop-color="#144744"/><stop offset="1" stop-color="#0e1117"/></radialGradient>',
        "</defs>",
        '<rect width="1920" height="1080" fill="#0e1117"/>',
        '<ellipse cx="1360" cy="520" rx="760" ry="660" opacity=".45" fill="url(#glow)"/>',
        '<rect width="1920" height="1080" fill="url(#grid)"/>',
        # Left big hook text (keep bottom-right corner clean for platform duration badge!)
        f'<text x="520" y="450" font-family="Noto Sans CJK SC" font-weight="bold" font-size="188" fill="#f4f7ff" text-anchor="middle">{headline_top}</text>',
        f'<text x="520" y="730" font-family="Noto Sans CJK SC" font-weight="bold" font-size="188" fill="#ffcb54" text-anchor="middle">{headline_bottom}</text>',
        # Right visual motif card
        '<rect x="1080" y="190" width="680" height="580" rx="36" fill="#103536" stroke="#2ee6c5" stroke-width="5" stroke-opacity=".8"/>',
        f'<text x="1420" y="540" font-family="DejaVu Sans" font-weight="bold" font-size="220" fill="#2ee6c5" text-anchor="middle">{formula}</text>',
        "</svg>",
    ]
    svg_path = HERE / "cover.svg"
    png_path = OUT_DIR / "cover.png"
    svg_path.write_text("\n".join(parts), encoding="utf-8")
    subprocess.run(["rsvg-convert", str(svg_path), "-o", str(png_path)], check=True)

    with Image.open(png_path) as im:
        assert im.size == (1920, 1080), im.size
        for w, h in [(168, 94), (960, 540)]:
            im.resize((w, h), Image.Resampling.LANCZOS).save(HERE / f"preview{w}.png")

    size = png_path.stat().st_size
    assert size < 2_000_000, f"cover.png exceeds 2 MB ({size} bytes)"
    print(f"Cover rendered for '{TITLE}' -> {png_path} ({size / 1024:.1f} KB)")
    print(f"Mobile readability check: {HERE / 'preview168.png'}")


if __name__ == "__main__":
    render_cover()
